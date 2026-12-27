# Changes against upstream

Based on [acbrazzl/fusion-to-solidcraft](https://github.com/acbrazzl/fusion-to-solidcraft), commit `a8e94dedf3`
(2026-11-11), Apache-2.0, Copyright 2026 Total Overwatch Productions LLC (see `LICENSE` and `NOTICE`). Upstream's
`.github/` (CI) is left out. Everything below was changed or added in this repository, November 2026, while moving a
real hub of 215 designs. Code comments marked `Crosslink <date>` belong to these changes.

## New tools

- **`fusion/InventoryHub`**: lists every design of the hub and sorts it into a bucket (`parametric`, `mesh-base`,
  `geometry-only`, `not-a-design`, `unreadable`) with the reason, flags (assembly, big, no real Fusion work) and
  what happens to it next. Writes `inventory.json`, `inventory.csv`, `inventory-summary.txt` and
  `lists/<bucket>.txt`. A design read at the same version is not opened again.
- **`fusion/common/f2s_buckets.py`**: the bucket rule in one place, plain Python, shared by InventoryHub and
  ExtractTimeline so the inventory's promise and the extractor's decision cannot drift apart.
  `fusion/common/test_buckets.py` checks it, also against timelines already extracted.
- **`fusion/CrosslinkNightRun`** (add-in) and **`fusion/nightloop.py`**: unattended extraction. The add-in runs
  ExtractTimeline when a request file appears; the loop outside Fusion asks for rounds, watches Fusion's memory and
  restarts Fusion between rounds until nothing is left to extract, then translates, plans the next pass and
  fetches the states the translator asked for, until nothing new is needed (`--extract-only` to stop after the
  extraction). It counts the work left from the inventory and the wanted list (`--select list` for a pass of
  step 5, `--mem-cap` for smaller machines).
- **`next_pass.py`**: after a translator run, writes the list of frozen states the next extraction should fetch.
- **`compare_runs.py`**: compares two translator runs design by design.
- **`install.py`**: copies the Fusion scripts (and optionally the add-in) into Fusion's API folder on macOS and
  Windows.

## Runtime limits and SolidCraft CLI timing

- `timeline_to_solidcraft.py` records per-design wall time and every SolidCraft CLI/MCP call in the
  design's `.coverage.json` and in `rebuild-report.json` (`runtime`, `cli_calls`, `cli_statistics`).
  The aggregate `run.runtime` contains design/CLI totals, per-command statistics, interrupted and
  omitted counts, and how many designs had no timing information.
- `--time-limit SECONDS` omits a design when its previous `runtime.design_seconds` is greater than
  the limit. Omitted designs are recorded in `run.omitted` and are not counted as successful. If the
  option is omitted or no previous duration exists, the design is tried. Interrupted prior runtimes
  are retried unless their recorded duration already exceeds the limit.
- `--cancel-time SECONDS` interrupts each design at its deadline, closes its sessions, removes stale
  `.sc` outputs, and writes `status: "interrupted"` with `runtime.interrupted: true`. Both options
  default to unlimited and are propagated by `fusion/nightloop.py` to the translator and
  `next_pass.py`; `next_pass.py` uses the time limit when selecting designs. All values are seconds,
  matching `solidcraft-cli` timeout units. `migrate.py` also accepts `--timeout SECONDS` and propagates
  it through measurement, conversion, and snapshot calls. All time options are integer seconds.
  `fusion/nightloop.py` and `golden/run_golden.py` propagate `--time-limit`, `--cancel-time`, and
  `--verify-timeout` to the translator. `fusion/nightloop.py` also accepts `--no-retry` and
  `--constraints` and forwards them to the translator. For low-hanging-fruit cycles, a suitable
  invocation is `--max-passes 2 --no-retry --verify-timeout 900 --time-limit 1800 --cancel-time 2000`;
  these are invocation caps, not new defaults. Runtime limit options do not participate in the result
  fingerprint.
- `golden/test_runtime.py` covers call timing, ordinary timeouts versus cancellation, prior-duration
  filtering, aggregate statistics, nightloop/next_pass propagation.


## ExportAllDesigns

- Added the missing `get()` helper: upstream calls it in `measure()` without defining it, so the manifest recorded
  0 bodies and 0 volume for every design.
- Documents that were open before the run are never closed; everything the script opened is closed without saving
  (Fusion flags some old designs as modified on open, and leaving those open filled the session).
- A repeatable backup: later runs export only new designs and new versions (decided from the hub listing, without
  opening), keep older exports in `_previous/` (`KEEP_PREVIOUS`), move the files of moved or renamed designs before
  exporting anything, keep the files of deleted designs (`gone_from_hub`), write under a temporary name, keep the
  last good export when one fails (`last_error`), keep stable `(2)` names for duplicates, and append to
  `backup-log.txt`.
- Every hub listing call is retried with exponential backoff (7 tries, about 30 s); one that keeps failing stops
  the run with the folder named instead of a traceback, and a design or project is never skipped silently (it would
  be marked `gone_from_hub`).

## ExtractTimeline (the JSON `SCHEMA`, 16 upstream, 26 now)

Reading more of each design:
- Splines carry `nurbs` (control points, degree, knots, weights) and `samples`; sketch texts carry words, font,
  height and outline curves.
- Every feature gets `x`: its readable properties as data (parameters with expressions, points, vectors, matrices,
  the bodies, faces, edges, planes and axes it refers to), the bodies and faces it made, and for features that
  consume their inputs (Combine, Split, Remove, Shell, Draft, Hole) the inputs read with the model rolled back to
  just before the step. A feature that is the input of another (what a pattern repeats) is recorded by name.
- Every step gets `bodies_after`: each body with name, extent, volume, centre of mass and a pick point;
  `parent_component`; times per step.
- Timeline groups are expanded before reading (a whole history inside one collapsed group used to come out as a
  single step).
- Extrude profiles that cannot be read in the finished model (Press Pull) are read with the model rolled back.
- A text parameter (Fusion's "Text" type, used for engraving) has no numeric `.value` and threw reading it, which
  aborted the whole parameters loop and silently lost every parameter after it in Fusion's list order, numeric or
  not. Only that one parameter is skipped now.

Geometry from Fusion where a step cannot be rebuilt:
- After a base or derive feature, and for every step the rebuild asks for (`STATE_WANTED`), the bodies the step
  made or changed are exported as `<design>.base<step>.step` (a frozen state). Bodies Fusion leaves out of the export
  are copied and written through a scratch document. Light bulbs are switched for the export and put back; nothing
  is saved.
- Mesh bodies are written as STL when they appear; `<design>.basefinal.step` holds the finished design with every
  body, hidden ones included (a plain STEP export only writes visible bodies).
- Mesh bases (schema 26): a design that starts from a converted mesh and is modelled after it is read from the step
  after its last mesh step; that state is its starting body.

Big hubs and big assemblies:
- Collections over `ITEM_CAP` are not read item by item (Fusion rebuilds a face list on every `.item(i)`, which made
  one design take 20 minutes at 100 % CPU).
- Designs with mesh features are not rolled back; per-step measuring has a time budget per design.
- Body lists up to 6,000 bodies; bodies of linked designs are read once per placement and stored once per design
  (`linked_sets`), and a linked design is hidden as a whole for state exports.
- States are fetched in portions (`STATE_CHUNK`) and the run stops cleanly when Fusion's memory passes `MEM_CAP_GB`,
  so the night loop can restart Fusion.
- `status.txt` names the design being read.

Which designs are read:
- Designs come from InventoryHub's `inventory.json` and are opened by ID, without walking the hub (falls back to the
  walk without an inventory).
- A design already read is skipped. It is read again only when Fusion saved a new version of it, when a newer schema
  changes something for it (`still_current`), or when the rebuild asks for a state its file does not hold yet
  (`states_missing`). A design read again keeps the frozen states it had.
- Records where the timeline marker stood when the design was saved (`marker_position`, `timeline_count`).

## timeline_to_solidcraft.py (the translator)

- Builds each step in an open SolidCraft session (`solidcraft-cli mcp --headless`) and compares the rebuilt bodies
  with Fusion's after every step (lockstep); a step the engine refuses is taken out so the rest still builds.
- Closes the whole SolidCraft subprocess tree on Windows with `taskkill /T /F`, makes session cleanup idempotent,
  and closes remaining sessions when translation exits.
- Starts POSIX CLI sessions in their own process group and kills that group during session cleanup.
- Supports Fusion's Through-All extrusion extent, including cuts that have no distance or target expression.
- Translates full-length cosmetic and modeled threads when a cylindrical face and thread designation are recorded; partial threads remain frozen.
- Uses exported state for Cut/Paste Body when the timeline records the source body but no transform mapping.
- Carries Snapshots forward when their bodies match the preceding state, with exported-state fallback otherwise.
- Translates perpendicular sketch- and edge-path sweeps, including the curve/profile helpers they require and conservative rejection of unsupported sweep options.
- Translates Delete Face using the recorded face picks and SolidCraft's healing behavior.
- Translates solid lofts between recorded free-end sketch sections, while leaving rails, connectors, and other end conditions frozen.
- Tracks spline and ellipse curve IDs and rejects profile selections that cannot be rebuilt faithfully.
- Profile picks: the right sketch point for sketches off the XY plane, and profiles matched to SolidCraft's own
  regions by area and centroid.
- Many more features: Box, Cylinder, Sphere, Move, Combine, Hole (simple, counterbore, countersink, clearance,
  tapped), Remove, Scale, Mirror, Split (plane, face, curved tool), rectangular and circular patterns, copied
  bodies, sketch texts, splines, ellipses, Offset Faces, Shell, revolve about any axis, components.
- Frozen states: a step that cannot be rebuilt takes Fusion's result from its state file, and the steps around it
  stay editable. Mesh bases start from their converted mesh.
- Grades per design: `exact`, `exact-with-frozen-steps`, `partial-but-matching`, `imported-as-is`,
  `volume-mismatch`, checked against Fusion's own measurements body by body.
- Every design that does not come back right with history also gets `<design>.geometry.sc`: its exact final shape.
- A parameter with Fusion's unit `""` (a plain count, no dimension) sent no `unit` at all, so the engine defaulted
  it to `mm`; mixed with an explicit length in the same formula, that turned a length into an area and the
  parameter failed to add (`golden/run_golden.py`: `DimensionlessParameter`).
- A join, cut or intersect extrude now passes `targets`, built from the bodies Fusion's own feature recorded, so it
  only touches those; without it, the engine joined every body the new volume happened to touch, merging bodies
  Fusion kept separate (`golden/run_golden.py`: `ExtrudeTargets`).
- Bodies end up in the components Fusion had them in, with Fusion's body names.
- A sketch's name in SolidCraft is now read back from the engine after it is confirmed built, not assumed from how
  many `sketch.create` calls this script itself issued. A face-picked extrude can make SolidCraft create a sketch
  of its own that the script never asked for; from there every later sketch's assumed name was one or more off,
  and a later feature's profile picks silently landed on a stranger's sketch instead of its own
  (`golden/run_golden.py`: `SketchNamingDrift`).
- A join/cut/intersect that Fusion recorded against one of two bodies sharing a name (a split
  that left "Top Cover" and "Top Cover") now lands on the one it actually named, found by that
  participant's own volume after the step, not by name alone -- a name shared by two bodies only
  ever stood for whichever was paired last. The total volume can still come out close to right
  even when the growth lands on the wrong one, so only checking each body's own volume catches
  it (`golden/run_golden.py`: `SameNameTargets`).
- A constant-radius fillet SolidCraft refuses because it would consume a whole face outright is
  now retried once at the radius the engine's own refusal names as the largest that fits, instead
  of being dropped. Dropped, it left that edge unrounded and its face bigger than Fusion's there;
  a later face-picked feature measuring from that face then silently took too much, and the error
  only became visible several steps further on, far from the fillet that actually caused it
  (`golden/run_golden.py`: `FilletRadiusRescue`).
- A symmetric extrude now passes `convention: legacy_per_side`: Fusion's own distance for one is
  what each side measures, same as typed into its dialog, but the engine's default instead reads
  that number as the total thickness and splits it in half between the two sides, quietly halving
  the solid (`golden/run_golden.py`: `SymmetricExtrude`).
- A join/cut/intersect's explicit `targets` now also includes a body that Fusion's own
  participant list never named but that `bodies_after` shows the step consumed anyway: a join
  whose new volume reaches a second body absorbs it, named there or not, and restricting the
  rebuild to just the named one leaves that second body apart, forgotten for the rest of the
  design (`golden/run_golden.py`: `ConsumedBodyTarget`).
- Writes `state-wanted.json` (what the next extraction should fetch) after every run.
- `--jobs`, `--verify-timeout` and an automatic second try of designs that ran out of time.
- A later run builds only designs whose input changed since the last one (`--full` builds all).
- A design saved with its timeline marker rolled back is rebuilt with SolidCraft's marker at the same place
  (`timeline.roll_to`): the steps after it stay in the history, and the result is the state Fusion shows. The
  extractor records the marker (`marker_position`); for older timelines it is found from the final bodies.
- A frozen state is still taken when SolidCraft leaves bodies out of the file and says so ("solid '…': not
  imported" or "left out"), as long as those are the only bodies without a partner. They are noted
  (`lost_on_import` per step, `bodies_lost_on_import` per design) and left out of every later comparison, so one
  refused body no longer stops every later state from being used. Such a design is graded at best
  `partial-but-matching` (`fidelity_capped`): it is short of those bodies.

## Documentation

- **README** rewritten as a step-by-step guide (install, steps 0 to 5 with their settings and outputs, grades,
  troubleshooting).
- **`AGENTS.md`** (and `CLAUDE.md` pointing to it): how an AI agent drives a migration, what the person does, where
  the agent stops and asks, how to read the result and improve it round by round.
- **`CONTRIBUTING.md`**: how to add a Fusion feature to the translator, prove it with a golden case and a before/after
  comparison, and send it back without design data.
- **`docs/windows-test.md`, `docs/windows-test-results.md`**: the Windows test plan and its results, including the
  full night loop over 215 designs.

## Known SolidCraft import limits seen along the way

All from Fusion STEP exports, SolidCraft CLI 0.41.0; worth reporting upstream with minimal cases.
- Some surface bodies are not imported ("SMLib export: not supported yet: a sheet touching itself along an edge";
  "the solid's only face … outer loop runs clockwise in (u, v)").
- Some solids come in as surfaces with volume 0 ("pcurves failed … off the spline's knot range on a rational net").
- One solid came in 12 % too large with no warning.
- A solid whose shell is not closed (edges used by four faces) is not imported ("edge loop … is not connected").
- Very large files are refused ("STEP file has more than 20000000 parameters").
- `solid.scale` with unequal factors about a point on an imported body can leave a body of volume 0.
