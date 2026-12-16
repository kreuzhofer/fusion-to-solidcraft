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
- Bodies end up in the components Fusion had them in, with Fusion's body names.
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
- A unitless parameter (a count, a factor) keeps its empty unit. Without it SolidCraft read a bare number as a
  length: a pattern counted by such a parameter was refused, and an expression like `(n * 25) * 1 mm` became an
  area, so the parameter was left out.
- Sketch constraints and dimensions are re-applied by default (`--no-constraints` turns it off; `--constraints` is
  kept and now changes nothing). Each sketch is first built alone with them and read back; one whose curves they
  move, or that SolidCraft refuses, is drawn without them (`relations_dropped`). Dimensions keep Fusion's names:
  `d1` is reserved as a parameter holding the dimension's expression before anything is built, so a change of d1
  reaches the sketch and not a feature SolidCraft would have named d1. Curve end points, the sketch origin, points
  on curves, midpoints and linear dimensions along x, along y or point to point are translated now.
- A hole whose step can be checked against Fusion starts above the part and runs along its direction to its face,
  so it stays on that face when a parameter moves it (a plate made thicker). Where that does not build or does not
  match Fusion (something stands above the hole), the hole is placed as before (`fallback_because`). Handlers can
  offer such a fallback for any step.
- A feature takes its profiles from the sketch SolidCraft really made for it. The translator counted `sketch.create`
  commands, but an extrude of a face makes a sketch too, and every later feature reached for the sketch before its own
  ("there is no profile 2 in Sketch5"); now the name is read from the build after each sketch.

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

- A step that does not match Fusion is built once more with the relations of the sketches before
  it left out, then with those of the nearest sketch alone; the first that matches is kept, and a
  try that does not help puts everything back. A sketch dimension can change which of two faces
  in one plane SolidCraft (0.59 to 0.66) resolves a later Press Pull pick to. On the design where
  this showed, three steps that had to be taken from Fusion are rebuilt again. No golden case yet:
  the face naming has not been reproduced with an invented shape.

- The retry above runs only for a step that picks a face or an edge, looks at most 80 commands
  back and tries at most 8 times per design: taking relations out further back made SolidCraft
  replay the script, and a design of 2,400 bodies got through half as many steps in the same time.
  Limited this way it is as fast as before, and the design it was made for still recovers.
- `--build-cache FILE` (or `$CROSSLINK_BUILD_CACHE`) keeps every step check's result and reuses it
  when the same script, imported files and engine come again. A run after a translator change
  builds only from the first command the change touched. The final build of each design is never
  taken from the cache.

- A join, cut or intersect (extrude, primitive, revolve, sweep, loft) names the bodies Fusion
  changed at that step as its targets, with the command as before kept as the fallback. Without
  targets SolidCraft joined a piece that touches nothing into a new body (Fusion keeps it in its
  body as a separate lump), and cut or joined only bodies of the active component, so a body
  inserted from a Fusion state was out of reach. Golden case JoinApartPiece; the golden run now
  also fails a case when a step's bodies do not match Fusion's, not only its total volume.

- `--step-reader cadmpeg` (or `$CROSSLINK_STEP_READER`) reads STEP files with SolidCraft's cadmpeg
  reader wherever the result pairs with Fusion's bodies (frozen states, import steps, designs
  imported as they are, the geometry copy) and with the default reader where it does not.
  SolidCraft 0.62 to 0.66 read a 6 MB state file in over 5 minutes with the default reader (0.59:
  88 s); cadmpeg reads it in 6 s, the same bodies. On 30 sampled state files cadmpeg gave the
  same bodies for 28 and open shells for 2, which the check sends back to the default reader.

- A design saved with its timeline marker rolled back was rolled to the wrong place when a
  suppressed step (or a step inside a mesh base) stood before the marker: those steps left no
  entry in the list of where each step's commands end, so the marker went one step too far for
  each of them (a mesh-base design came back with the extrude after its marker). Golden case
  MarkerAfterSuppressed.
- A step with no recipe that only takes bodies away (a Delete Face of a body's every face, a
  component whose body is gone at the end of the timeline): Fusion records it as changing no
  body, and the rebuild kept the bodies, so every later step was compared with bodies too many
  and frozen, or the design ended with a body Fusion does not have. Now, when every Fusion body
  after the step has its partner and the rebuild's leftovers are the partners of bodies Fusion
  had before the step and not after it, they are removed (the step counts as frozen, "takes
  bodies away only"). Golden case StepTakesBodyAway.
- A body brought in from a Fusion state by the cadmpeg reader can pair with Fusion's body and
  still fail SolidCraft's check, so every later hole or extrude on it was refused ("SMLib's
  check fails it as it was before this feature"; seen on mesh bases converted in Fusion). When a
  step is refused that way, the state that body came from is read with the default reader and
  the step is built again (`state_reread`); once per state file. The bodies a state brought in
  are told by their pairing with Fusion's, as an imported body often takes the name of the one
  it replaced. On SolidCraft 0.66 this gives back 2 holes on a converted mesh and 3 extrudes and 2
  holes on an assembly that the cadmpeg change had frozen. No golden case: the failing bodies
  come from converted meshes and have not been reproduced with an invented shape.

- A cylinder primitive is read from whatever faces Fusion left of it: wall pieces of one radius
  (a cut through two bodies leaves one in each), caps, or only a cap that is a whole disc. The
  cylinder is the smallest that holds every wall piece and cap; a plane wider than the cylinder's
  disc is a face of the body it ends on and no longer sets its height (a boss joined onto a
  drilled plate filled the hole). Where the old reading differs, it stays as the fallback. An
  offline check over the library (the cylinder's volume against the volume Fusion added or
  removed at that step, no build) finds 169 of 231 cylinder steps exact, before 113; 62 steps
  could not be read at all before, 2 now. Golden cases CutThroughTwoPlates, BossOnDrilledPlate.

- A box primitive is read from the faces Fusion left of it as well. Across an axis with a face at
  both ends, those are the ends. An end without a face: for a join, where the box's other faces
  end first (a face in one plane with a face of the body it joins is merged and reaches beyond
  the box); for a cut, where they end last, and where only one face is left across an axis, the
  cut body lost what lay beyond it. A box or cylinder read smaller than the volume Fusion added
  or removed at that step is not used. Offline over the library: 74 of 86 box steps exact, before
  64; 22 could not be read before, 9 now. Golden case BlockAndSlot.
- `TorusFeature` is translated (`solid.torus`) when the torus is left whole: its face gives
  centre, axis and both radii. Golden case TorusRing.

- An Offset Faces (Press Pull on faces) step picks its faces on the bodies Fusion moved them on: one
  `solid.offset_face` per body, each naming its body, with the command as before kept as the fallback. Without the
  body, SolidCraft refused faces of two bodies in one command ("no face at" the second body's point), and a point
  on the faces where two bodies touch (the halves of a split, a body and the copy it was cut from) went to the wrong
  body or was refused ("on Body1 and Body1 (1) at once"). Golden case OffsetFacesTwoBodies.

- A handler may give several other ways to write its step (`fallbacks`), tried in turn while the last did not
  build or did not match Fusion; the report says which was used (`fallback_used`). A way the handler marks strict
  (`strict_ways`) is one written with another command than Fusion's: it must also change each body's volume by what
  Fusion's step did (within 1 % of that change plus the measuring floor), as a few per mille of a whole body can
  hide a face extended differently.
- Where SolidCraft refuses the offset of flat faces ("the local operation's body fails its check", "its offset's
  loops cross", "a vertex tolerance over 1 mm"), the faces are moved with `solid.transform_face` by the same
  distance along their normal (an expression, so it follows the parameter), and then pushed or pulled as an extrude
  of each face (a cut inward, a join outward). The side a face moves to is read from where Fusion had it after the
  step; where that is not recorded both sides are tried. The plain offset as written before comes last. On 18 test
  designs this rebuilds 9 more Press Pull steps in 3 designs. Golden case PressPullThroughHole: the top of a cube
  pushed down through a cross hole, which only the extrude builds.
- When every way of such a step fails and the last one built something else, the frozen state takes over from the
  bodies as they stood before the step (as after a step that did not build). Paired after the wrong build, the body
  the state replaces was not always found, and it stayed twice.

- A sketch's relations are kept only where SolidCraft finds the same regions with them as
  without (16 Dec). The curves can stay where they are and the regions still change: one
  design's first sketch had 23 regions without its relations and 22 with them, so its extrude
  took the wrong ones and came out 5 % short, and every later step was frozen. The kind of
  relation that changes the regions is left out (`relations_regions` in the report), else all of
  them. A step that picks profiles by number may also be retried without earlier relations.

- A feature made inside a component whose occurrence stands elsewhere in the design is built where
  Fusion's bodies are. Fusion records such a feature in the component's own coordinates (its
  sketch's plane, the faces and body it made, a hole's position and direction, a pattern's
  directions, a move's matrix), while the bodies after the step are where they stand in the
  design; the rebuild put the feature at the component's origin ("built, but not what Fusion
  had", "position is not on a face of a body"). Where the occurrence stood is worked out per step:
  the placement that carries the bodies a step made onto Fusion's (centre of mass, a point on the
  body, the box; turns from the occurrence's transform and along the world axes), carried to the
  steps between two moves of the occurrence (a Snapshot, a joint, or Fusion's bodies of the
  component moving at a step of another component), else the occurrence's recorded transform
  for the steps after its last move. The step as recorded stays as the fallback. A box turned off
  the world axes is built where it was recorded and moved into place. Golden case
  MovedOccurrence. A handler's fallback can now be a list of ways tried in turn.

- A Snapshot step (a position captured after occurrences were dragged) is translated: each
  component whose bodies moved is moved by the one rigid motion that carries every body of it
  from where it stood before the step to where it stands after (centre of mass, a point on the
  body, its box). The turns tried are those along the world axes and those between placements of
  the component seen elsewhere in the timeline; where several fit (a body that looks the same
  turned), no turn is preferred. A Snapshot that moves no body is carried. Before, every
  Snapshot was taken from Fusion as a frozen state. Golden case CapturedPosition.

- Sketches: a line whose two ends lie together (shorter than 1e-6 mm; Fusion keeps such
  leftovers) is left out instead of failing the whole sketch and every feature on it (5 sketches
  in 5 designs). A sketch that is empty (no curve, text, region or point but its origin) is
  drawn as the empty sketch it is, or carried where its plane was not recorded, unless the step
  before it is a MeshPlanarSection or a later step names it: a mesh section sketch reads empty
  to the extractor while a later loft takes a 9350 mm2 region of it. Golden case SketchLeftovers.

- Lofts are translated (16 Dec): a loft through two or more sections without rails, free at both
  ends, becomes `solid.loft` through the same regions. A section that is a sketch profile (or
  several of one sketch) is found by area and centroid among the regions SolidCraft finds in the
  sketch; a planar face of a body is given by a point on it. Surface lofts, rails, closed lofts
  and tangency or direction end conditions (their angle and weight are not in the timeline) stay
  frozen, as does a section whose profile lies off its sketch's plane (a sketch with curves at
  several heights, which the rebuild draws flat). On the test designs 6 of 9 lofts rebuild.
  Golden case TwoRectangleLoft.

- Modelled ISO metric threads are translated as `solid.thread` with Fusion's designation, class,
  hand and length, on the cylinder an earlier step made for the thread's body (coaxial, over the
  threaded stretch, on the side of the root the thread is cut from). SolidCraft cuts the basic
  profile at the middle of the class (flat root P/4 wide), Fusion a rounded root: SolidCraft's
  groove is 2 to 3 % smaller, so the step must also change the body's volume as Fusion's did
  (`strict_ways`). Without that one design passed every step and ended 0.11 % off Fusion's volume.
  Threads on small bodies therefore stay frozen. Golden case ModelledThread (an M12x1.75 6g shaft
  against the ISO profile worked out by hand).

- A shell takes the faces Fusion's shell names as its input (read before the step) with its
  tangent chain setting, or for a closed shell the body it hollowed; the faces worked out from
  the cavity stay as the fallback. A closed shell used to pick the walls of its own void ("no
  face at"), and an opening on a slanted face was missed. Golden case ClosedShell.

- A rectangular pattern of features leaves out the copies Fusion switched off. The timeline does
  not list them (`suppressedElementsIds` is not read), but the faces the pattern made show where
  copies stand: a copy whose patterned faces, moved by its offset, are not among them is left out
  (`skip`). A symmetric pattern measured by extent counts the distance from the original to the
  last copy on each side (a die's pips at -40, 0 and 40 mm for 3 over 40 mm), not over both. The
  pattern as written before stays as the fallback. One die design rebuilds all 5 of its patterns
  (now exact). Golden case PatternLeftOut.

- Pipes along curves of one sketch, round, over the whole path, are translated as `solid.pipe`
  (diameter, and the wall of a hollow one). Golden case HollowPipe.
