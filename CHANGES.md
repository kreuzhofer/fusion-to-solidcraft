# Changes against upstream

Based on [acbrazzl/fusion-to-solidcraft](https://github.com/acbrazzl/fusion-to-solidcraft), commit `a8e94dedf3`
(2026-11-11), Apache-2.0, Copyright 2026 Total Overwatch Productions LLC (see `LICENSE` and `NOTICE`). Upstream's
`.github/` (CI) is left out. Everything below was changed or added in this repository, November 2026, while moving a
real hub of 215 designs. Code comments marked `Crosslink <date>` belong to these changes.

## New tools

- **`.github/workflows`**: every pull request runs the golden suite on Linux, Windows and macOS with one pinned
  SolidCraft (`ci/solidcraft.txt`, fetched and checked by `ci/get_solidcraft.py`), compiles every script on Python 3.9,
  tests the bucket rule and refuses design data. Every night the suite also runs on the newest SolidCraft and the result
  goes into one issue.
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
- SolidCraft 0.77 prints the warnings of the imports before the error, up to hundreds of lines, and the translator
  took the first line as the reason: a refused step showed a harmless warning, its answer was not kept in the build
  cache, and the other ways that depend on `error: step N (command)` were not tried. The reason is now read from the
  `error:` line (`cli_error`). Golden check "error behind warnings".
- A finished script that does not build from nothing no longer loses the design's rebuild. The steps are checked in an
  open session, and SolidCraft 0.77 accepted a face move there (the body had just been measured) that `eval` and `run`
  refuse. The design is now translated once more, with every check from the refused command on built from nothing, so
  that step takes another way or Fusion's state (`clean_from`, `clean_build_refused` in the report). Golden check
  "clean build".
- A step written another way than Fusion's is refused when it changed the volume by the opposite of what Fusion's did: a
  face moved 2 mm the wrong way (25 mm³ on a body of about 1,000,000 mm³) was within the noise allowed. Golden check
  "opposite change".
- A design without history whose final state file does not give Fusion's bodies is imported from the STEP file of the
  safety export instead, where that pairs with all of them (`other_export`, `import_source` in the report). Fusion does
  not write a body the same way twice: read again a month later, one bought part had 5 of 3,090 edges fewer and came in
  open. Golden check "other export".
- A base feature with nothing in it (no body in its state, none in Fusion after it) is carried. Its STEP file has no
  solid, which SolidCraft refuses, and the step failed. Golden case EmptyBaseFeature.
- A pattern or mirror finds the feature it repeats by its place in Fusion's timeline, not by its name: names repeat
  (every component has its Extrude1), and the later of two features of one name was taken. A feature whose result is
  taken from Fusion (frozen) is no longer remembered under the name its own try had: a later feature of the rebuild got
  that name, and a pattern of the frozen one repeated the later one. Where such a pattern was switched off in Fusion,
  no check could see it. Golden check "pattern seed" (FrozenSeed, SharedName).
- A pipe, a sweep or a pattern along a path may run along a spline of the sketch. Golden case PipeAlongSpline.
- Sketches are put on their faces (`attach_faces`) in one open design, which builds it twice and once more from nothing,
  however many sketches it has; only a sketch that changes the bodies costs more. Until now each sketch took up to
  eight builds of the whole design, and a design whose build takes more than 25 s was left out: 26 of the 78 designs of
  one library with such sketches, more on a busy machine. Their sketches stayed fixed in space and did not follow a
  parameter. The checks are the same as before, and the old way is kept for where an open design cannot do it. After
  an hour no more sketches are tried: those already good stay on their faces, the others are reported as "no time
  left". Golden check "face sketches".
- An open design is taken back to an earlier step by undo only where that is the faster way. After a heavy command in a
  design of 2,400 bodies each undo took 40 s, and going back 500 steps would have taken hours; applying the commands
  again to a new design took two minutes. Golden check "slow undo".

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
  Where a component is placed several times, each copy is moved by itself (2 Jan): its bodies
  have the same names in every copy and are told apart by their order, which Fusion keeps.
  Copies that move alike are moved by one command. Before, a repeated name made the step fail.
  Where several turns carry a block along the axes to its new place, one is taken: the result is
  the same block. A component of several bodies turned by any other angle is placed by their
  centres and points. Golden cases CapturedCopies and CapturedPlate.

- An occurrence placed again (a component copied and pasted, or placed once more) is translated:
  its bodies are copies of bodies the design already has (same component, name, faces and
  volume), carried by the one rigid motion that takes them onto Fusion's new bodies (centre of
  mass, a point on the body, the box). The turns tried are those between the component's
  recorded placements, those seen for it elsewhere in the timeline, then the world axes'; where
  none fits or several do and the occurrence has several bodies, their centres and points fix the
  motion (every one must land within 1e-3 mm). A single body that several turns fit is copied only
  where one turn between the recorded placements decides, else the step stays frozen. The bodies
  are copied with `solid.move` and `copy`, so the copies follow what the rebuild does to their
  source before the step. Before, every such step was taken from Fusion as a frozen state.
  Offline over the three big assemblies that have them, 256 of 532 such steps are found (51, 51
  and 154), and copies checked alone on Fusion's state files pair with Fusion's bodies. Most of
  the rest are single screws and nuts turned about their own axis (a joint placed them), whose
  turn at that step Fusion did not record: the recorded transform is the last placement. Golden
  cases PastedOccurrence, PastedTwoBodies.

- A chamfer of a distance and an angle, or of two distances, is written as one (`angle`,
  `distance2`); before, every chamfer was written with equal distances, which cut another bevel
  (+16 % and +33 % on two designs). Which of the two faces Fusion measures from does not map onto
  SolidCraft's choice (the face facing up most): both are tried, then the equal-distance chamfer as
  before. On the test designs this rebuilds the 3 such chamfer steps (3 designs). Golden case
  ChamferAtAngle.
- A fillet whose recorded edge pick lies on no edge is rebuilt from the round faces Fusion made
  (16 Dec). Where the fillet was given a face (all its edges are rounded) or an edge it consumed
  had no start and end, the extractor recorded the face's origin, a circle's centre or the middle
  of an arc's chord ("no edge at [0, 0, 5]: the nearest edge is 15 mm away", or a pick where
  earlier rounds meet). A cylinder of the round stands for a straight edge, a torus for a circular
  one; the edge lies beyond the face's point seen from the round's centre. Picks on those edges
  stay, the others are replaced; the picks as recorded are tried first. A fillet without any edge
  picks is built from its round faces the same way. On 20 small test designs this rebuilds 10
  more fillet steps in 7 designs. Golden case FilletOfAFace.
- A fillet whose edges SolidCraft refuses to round together ("the blend would break through a
  wall into the hollow behind it": the inside and outside corner of a thin wall) is tried one edge
  at a time, in reverse order and then in the order given (2 more steps in one test design).
  Golden case TubeCornerRounds.

- A sketch moved onto a face after the translation (`attach_faces`) must leave the bodies as
  they were also just before the first frozen step or removal after it, not only at the end
  (16 Dec). A frozen step puts Fusion's own bodies in, so the end looked the same whatever the
  steps in between built: in one design the attached sketch sat elsewhere on its face, its cut
  removed nothing, and the steps up to the frozen one were reported as checked although the
  saved script did not build them. Such an attachment is now left out.
- An import's volume offset is kept as a share of the body's volume, not in mm3 (16 Dec), so
  a body that a later step makes much smaller carries a correspondingly smaller correction.

- A spline that another curve ends on (not at the spline's own end) is drawn from Fusion's
  control points and knots (`sketch.spline.control_knots`), where SolidCraft can draw it exactly
  (clamped, weights all 1 or degree 2). Drawn as a fit spline through 33 of Fusion's samples it
  strays from the curve by up to a few tenths of a millimetre, the curve ending on it ends beside
  it, and the region that closes there is lost: a jaw cut into an outline stayed part of it (one
  region of 2,378 mm2 for Fusion's 1,971 and 408), so the extrude came out 21 % too large. The
  sketch's report says how many (`splines_exact`). Golden case SplineJaw.
- Extrude extents that were left out or not translated:
  - Offset Start: the extrude starts `start_offset` from the sketch plane (a pocket started
    above a floor cut the floor away instead, -22 % volume).
  - Through All is translated (`through_all`); Fusion records no direction, so the sketch
    normal's side is tried first, then the other.
  - To Object with a second side, and To Object with an offset: Fusion counts the second side's
    distance and the offset by its own sides, SolidCraft by the object's; the other sign is tried
    when the first does not match (a rib that ran 10 mm the wrong way).
  The extrude as written before is always among the ways tried (`extent_ways`). Golden case
  PocketStartOffset.
- A join or cut that took a body into another one (Fusion joins every body the extrude reaches,
  and the body is gone after the step) names that body among its targets too, also for an
  extrude of a body's face. Without it SolidCraft joined only the face's own body and the other
  stayed a body of its own ("2 rebuilt bodies have no Fusion partner"). Golden case
  FaceJoinsNeighbour.
- The regions SolidCraft finds in a sketch were remembered by the sketch's Fusion name, and every
  component has its own Sketch1: a later sketch of the same name was matched against an earlier
  one's regions, the match failed and the profile was picked by its centroid, which for a ring or
  an L is not inside it ("two profile points pick the same profile", or the wrong region). The
  regions are now found again for each sketch. Golden case TwoSketchOnes.

- A state is read again with the default reader only when its file is under 3 MB (16 Dec).
  SolidCraft 0.66's default reader takes minutes for a large file and every later check replays
  the import: a design with 7.5 MB states ran for over an hour. Larger states stay frozen.

- A state read again by the default STEP reader (`state_reread`, see above) keeps the names the
  cadmpeg reader gave its bodies (16 Dec). cadmpeg names a body after the file, the default
  reader after the file's product, and the commands after the import name the bodies (a
  combine's target and tools, an extrude's or a primitive's `targets`, `face_body`): such a step
  failed to build again and stayed frozen. The bodies the default reader brings in are renamed
  pair by pair, in the order both readers list them, where each pair is the same body by volume
  and box; otherwise the state is not read again. The check `reader names` in the golden run.
- The read again also applies where SolidCraft names the failing body otherwise: a combine's
  tool ("SMLib's check fails body `Y` as it was before this feature"), a split's or extrude's
  body whose result its check refuses ("the first operand already fails it", or a result that
  fails although the operands passed), and to bodies brought in by an import step (a base
  feature read by cadmpeg), not only by a frozen state. On SolidCraft 0.66 a hole into a base
  feature's body that the cadmpeg reader read with 1,423 failed tests builds again (the design
  is exact again, as on 0.59). No golden case for the cadmpeg side: every invented STEP file
  (exported by SolidCraft, with exact or converted-mesh bodies) reads into bodies that pass the
  check; the failing files are Fusion exports of converted meshes.
- A boolean SolidCraft's kernel refuses ("SMLib boolean: ...", such as "a merged vertex needs
  tolerance ... to cover its certified gaps") on a body that the cadmpeg reader brought in is
  tried once more with that import read by the default reader (16 Dec): the body the refused
  command names (a combine's target or tools, an extrude's `targets` or `face_body`, a split's
  body). On one design a Press Pull join and a split of one body built on the default reader's
  reading and were taken from Fusion before. On a converted mesh the default reader's reading
  is refused just the same, at every step (each one a new frozen state), and the reads doubled
  the time of such a design: after 3 reads that did not help, a design is not read again for a
  refused boolean. No golden case: an invented STEP file reads the same with both readers.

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

- Sweeps are translated (16 Dec): a solid sweep of sketch profiles along a chain of body edges
  or sketch curves, without guide rail or guide surfaces and without taper, becomes
  `solid.sweep` with the same profiles and path, square to the path (Fusion's perpendicular
  orientation) or parallel, with Fusion's twist. Fusion's `distanceOne`/`distanceTwo` (a sweep
  along part of its path) are not in the timeline; a sweep that has them in its props stays
  frozen, and the lockstep check catches one that does not run the whole path. Golden case
  SweptEdgeBead.

- Path patterns along one straight edge are translated as `solid.pattern.path` (16 Dec). Fusion
  measures from the path's start (the edge's other end when the pattern is flipped): the
  original sits at the start point, a fraction of the edge, and with an extent the last copy at
  the pattern's distance from the start, so the copies stand (distance - start) / (count - 1)
  apart. That reading comes from the one path pattern in the library, so it is checked against
  the faces the copies made (each must be the original's faces moved along the edge) before the
  pattern is written; SolidCraft is given a point on the edge near the end Fusion runs from.
  Curved paths, chains of edges, symmetric patterns and copies switched off stay frozen. Golden
  case PathPatternSlots.

- Contour flanges on one open line or arc are translated as `sheet.flange` of type contour
  (16 Dec). Neither the flange's profile nor the sheet metal rule is in the timeline: the profile
  is the one curve that is not construction of the sketch just before the flange; the thickness
  is read off the flange's own faces (a face at an end of the contour, square to it, is thickness
  by height across); a rule `Fusion <t> mm` of that thickness is made for it (its K-factor and
  radius stay SolidCraft's defaults, which the folded shape does not depend on). The material
  side is not recorded: the default side and then `flip` are tried. Edge flanges (their
  `edgeDefinitions` read as empty objects), unfold and refold stay frozen: SolidCraft 0.66
  refuses to unfold a sheet once a feature that is not sheet metal changed it ("would lose what
  Extrude1 changed (not supported yet)"), and every unfold in the library follows such a Press
  Pull. Golden case ContourFlangeRing.

- Joints and motion links are translated like a Snapshot (16 Dec): a joint that moves no body
  is carried (the model is the same; the joint itself is not rebuilt), one that moves the bodies
  of a component moves them by the one rigid motion that fits. Golden case JointMovesBlock.
- ExtractTimeline schema 28 (16 Dec) records what the rebuild found missing: each step's health
  (`health`, `health_message`: a fillet whose edges were lost rounds nothing), why an input would
  not read (`input_errors`), Delete Face's `deletedFaces`, loft end conditions with their angle and
  weight (`loft_ends`), the copies of mirrors and patterns (`elements`: transform, suppressed), what
  a fillet or chamfer edge set was given where it is not edges (`given`: faces with points on their
  edges, features), sketch curves and points off their sketch's plane (`z_mm`, `normal`) and
  projected ones (`reference`), sketch curves used as inputs as model geometry (`world`), the faces
  of a body used as a splitting tool, and sketch texts used as profiles with their extent and place
  in the sketch's list. A profile's centroid (`centroid_model`, `centroid_raw`) is in the sketch's
  own coordinates, not the model's: z is 0 on the plane. `still_current` reads a schema 27 file
  again only where this gives its rebuild something (`concerns_28`): 17 of 215 designs on the
  reference library (never a design that is not rolled back, or one of more than 300 steps).
- A sketch text used as a profile is found by its token, then by its place in the sketch's list,
  then by its words where one text of the sketch has them: tokens are not stable, and four text
  extrudes named a token their sketch did not hold. Golden case TextTokenChanged.
- A split whose tool would not read, made faces that all lie in one plane, and whose tool was
  extended, is a split along that plane. Golden case SplitToolUnread.
- Delete Face is translated as `face.delete` with heal, from the faces schema 28 reads before the
  step. Golden case DeleteRoundFace.
- A mirror of features (an extrude, a hole) is `solid.mirror` of the rebuild's features, combined
  first, as a new body as the fallback; a mirror whose plane would not read takes it from its
  copy's transform (schema 28 `elements`). Golden cases MirroredBoss, MirrorPlaneFromCopy.
- Fillet and chamfer picks (17 Dec):
  - A fillet over several bodies, one set on each, names each set's body, read from the round
    faces it made (each records its body): where two bodies touch, a pick on an edge both have
    was refused ("lies on edges of 2 bodies: name the one to round"). Tried first among the
    other ways (1 step in one test design). Golden case FilletTwoBodies.
  - Fusion rounds all the sets of one fillet together; the rebuild makes one command per set.
    Where an earlier set's tangent chain runs on into an edge a later set picks (a rim rounded
    2 mm all round once its corners are rounded 10 mm), that edge is rounded already and the
    later pick finds the smooth seam beside it ("the edge at ... is smooth: its faces meet
    tangentially"). Now also tried: the sets of one radius as one command, the largest radius
    first (1 step in one test design). Golden case RimInTwoSets.
  - Where the extractor recorded one point for several edges of a set (the corner they meet at,
    the same point five times), the other edges were not picked at all. Also tried: every edge
    a round face of the step replaced, picked in its middle (the face's box carried onto the
    edge), one command per radius as above, without tangent chains where Fusion rounded the
    sets without them (1 step in one test design). Golden case TwoEdgesOnePick.
  - A chamfer of one equal distance whose recorded pick lies on no edge (the corner a rounded
    corner's rim stood in for, "is equally near 2 edges") is tried again with a point on each
    bevel face Fusion made: each lies within the chamfer's distance of the edge it replaced.
    In a component placed elsewhere, the faces a fillet or chamfer made are carried into the
    design's coordinates first, as its picks are (they were read in the component's). Golden
    case ChamferOffTheRim.
  - On the test designs (SolidCraft 0.66): one design now exact (2 frozen fillets fewer), one
    with a frozen fillet fewer; in a third the chamfer rebuilds but a mirror after it is now
    frozen instead (SMLib's check refuses the rebuilt body there), so its counts stay the same.
- Fusion reads a number with its unit as one quantity: "0.9 / 2 mm" divides by 2 mm. SolidCraft
  puts the unit on what stands before it, (0.9 / 2) mm, so an expression Fusion reads as a length
  came out a volume ("spacing1: expression: cannot subtract a length and a volume") or, in
  inches, another number. A unit divisor is now put in brackets in every expression taken from
  Fusion (parameters and feature fields). Golden case DivideByLength.

- A box primitive turned against the world axes, new and whole (six faces), is made at the origin
  from the distances between its three pairs of faces and moved into place (`solid.box` stands
  along the world axes). Golden case TurnedBox.

- A cylinder primitive that joins bodies into one: Fusion lists the faces of the bodies it merged
  among the cylinder's own (cones, walls of other radii, their ends), and no cylinder could be
  read. Where the reading of all faces fails, the cylinder is read from the walls of one radius
  and axis (the larger first) and the planes across that axis within their stretch. Golden
  case CylinderMergesTubes.

- A box or cylinder reading was refused as smaller than the volume Fusion removed where the cut
  bodies overlap each other (a post standing through a plate as a body of its own): both lose
  the space they share, so their sum counts it twice. Where the changed bodies' extents overlap,
  each body's own change is what the primitive bounds. Golden case CutTwoOverlapping.

- A combine whose target and tool have one name (a split leaves "Body1" and "Body1" in one
  component) was written against itself ("a body cannot be combined with itself"): the name
  stands for one of them only. Where names among the bodies are not unique, the target and the
  tools are found by their recorded extent and volume among Fusion's bodies before the step, and
  their partners in the rebuild by shape; the combine by names stays as the fallback. On the
  test designs 3 combines in 3 designs rebuild (two of them now exact). Golden case
  SameNameJoin.

- Tapped holes take Fusion's thread class (`thread_class`). Fusion drills a tapped hole at the
  middle of the class's minor diameter (M12 6H: 10.274 mm, M4 6H: 3.332 mm); SolidCraft takes a
  drill that size only with the class, and refused the hole without it ("a M12 tapped hole takes a
  drill from 10.106 to 10.2 mm"). A thread Fusion models is made modelled too (`modeled`), and
  like a modelled thread that way must also change the body's volume as Fusion's did
  (`strict_ways`). The hole as written before stays as the fallback. One cosmetic M4 hole
  rebuilds; a modelled M12 one is still taken from Fusion (without targets the hole drills a
  body standing in the same place, with them SMLib refuses the boolean). Golden case
  TappedHoleClass.

- A scale about a sketch point takes the point's world position (it was given the sketch point's
  record: "origin must be a point"). In the one test design that has it, the scale now
  rebuilds, but the combine after it takes the scaled body, which SMLib's check fails, and is
  taken from Fusion instead (same count of rebuilt steps). Golden case ScaleAtSketchPoint.

- A pattern of faces that are exactly the faces one earlier feature made (a hole's wall) is
  translated as a pattern of that feature: SolidCraft patterns features, bodies or components,
  not faces. Other face patterns stay frozen. Golden case FacePattern.
- A modelled thread is also built as Fusion makes it (16 Dec), where SolidCraft's thread does
  not match: Fusion's groove is a trapezoid from the three diameters threadInfo records (major,
  minor and pitch, at the middle of the class), its root flat at the minor diameter (a hole's at
  the major), its flanks at the thread angle through the pitch diameter. SolidCraft's thread
  service cuts the basic profile, whose root is P/4 wide and 0.05 to 0.3 mm shallower: 2 to 4 %
  less groove, so every modelled thread on a small body stayed frozen. The face is moved to the
  crest (`solid.offset_face`, where it is not there yet; an earlier thread on the same face
  already moved it), the trapezoid is drawn on a plane through the axis and swept round it a
  pitch beyond each end (`solid.coil` of the sketch, right- or left-handed), kept to the threaded
  stretch by a cylinder (Fusion ends a thread square to the axis, also inside its face) and cut
  from the body. The groove's phase is read from Fusion's flank faces, so a bolt and its nut still
  fit. On a test the groove is within 0.08 % of Fusion's. SolidCraft's thread stays the first
  way tried, this one after it. All 10 such steps of the test designs (4 designs) rebuild, and a
  fillet and a combine after them that failed on Fusion's imported state; on a large design not
  built whole, 4 thread steps checked alone on Fusion's state before them match too (within
  0.2 mm3). Golden case
  PartialThreadAndNut (an M12 shaft threaded over half its length and an M12 nut, against the
  trapezoid worked out by hand).
- A hole on several sketch points makes a hole at each of them (16 Dec), not only at the first
  (`position`): one step in one test design had 3 of 4 screw holes missing. The points are
  moved as the first one is to `position` (a sketch in a placed component), and the one hole
  as before stays the last fallback. Golden case HolesOnSketchPoints.
- A tapped hole gives SolidCraft its thread class too (`thread_class`, 16 Dec): Fusion drills it
  at the middle of the class's minor diameter (M12 6H: 10.274 mm), which SolidCraft refuses for a
  bare M12 (its drills run from the basic minor diameter to the standard drill, 10.106 to 10.2
  mm) and takes within the class's limits. An H or B class only, whose limits hold every drill
  the bare thread takes; the hole without the class stays the fallback. One step rebuilds; the
  other refused one is a modelled tapped thread (Fusion's groove in the wall), still frozen.
  Golden case TappedHoleClass.
- A tool of a Combine join that touches no other body stays a body of its own in Fusion, under
  a new name (16 Dec); SolidCraft's join keeps it in the target as a separate lump, and the
  target came out with the tool's volume in it (+42 %). Such a tool (a body after the step that
  was not there before, with the tool's volume and box) is left out of the join and takes its
  new name, where no other body has it. 3 steps in one design rebuild (a fourth is a combine
  into a new component, still frozen). Golden case CombineKeepsApart.
- A tapped hole whose thread Fusion modelled (`thread.isModeled` in the hole's props) is drilled
  plain at its diameter into the body Fusion drilled (`targets`), then Fusion's groove is cut as
  for a modelled thread (see above) over the stretch its flanks cover (16 Dec). It was made with a
  cosmetic thread, and a bolt modelled in place inside the hole was drilled too. The tapped hole
  as before stays the fallback; the groove must change the body's volume as Fusion's did
  (`strict_ways`). One step in one test design. Golden case ModelledTappedHole.
- A sketch whose regions in SolidCraft are not the ones Fusion's features name (by area and
  centroid, and the sketch's region count) is redrawn where that gives them back (17 Dec);
  the drawing as it was stays otherwise (`regions_redrawn` in the sketch's report says how):
  - with its positions rounded to 1e-6 mm: Fusion keeps curves that meet only to its own
    tolerance (a circle 2.4e-7 mm past the corner it touches, a line 3.5e-7 mm short of an
    edge), the engine then lost a region and two profile points picked one region. Golden
    case NoisyCorners.
  - with every spline the engine can draw exactly drawn from its control points and knots,
    not only those another curve ends on: a fit spline through 33 samples strays from a
    spline loop 0.05 mm inside a rectangle, and the thin ring between them came out 3 % off
    in area or in pieces (its centroid then picked the loop's inside). Golden case SplineRing.
  - with a line that lies on another one drawn as construction: Fusion keeps a side drawn whole
    and again in pieces and finds its regions as if it were drawn once; the engine lost the
    regions beside it. Golden case SideDrawnTwice.
  Each of these and their combinations is tried; the first that finds more of Fusion's regions
  (or as many, and Fusion's count) is taken. With the points below, on the test designs 8
  extrudes and revolves in 8 designs that failed on their profiles match Fusion now (5 of the
  designs are exact now); two of them are revolves whose later steps had no body.
- A profile far too small to count (under 1e-4 of the feature's area, such as a sliver 0.0005
  mm wide between two lines Fusion kept apart) that SolidCraft does not find is left out of
  the feature's regions; the step is still checked against Fusion's bodies. Golden case
  SliverLeftOut.
- Profiles that are no region SolidCraft finds one by one, but together every region of the
  sketch (the same area to 0.1 % and the same centroid), are extruded as all regions: Fusion
  took them before curves were drawn across them that split them further in the rebuild.
  Golden case SketchDrawnOn.
- A spline whose points all lie at one height within 0.1 mm of its sketch's plane is drawn in
  the plane (`splines_flattened`); it was left out as leaving the plane. One sketch of 233
  splines 0.023 mm above its plane, its profiles at the same height, had one region left of
  Fusion's 45. Golden case SplinesAbovePlane.

- An extrude (join or cut) that takes sketch profiles and faces of bodies in one feature is
  translated (17 Dec): the extractor reads the faces apart (`profiles_unmapped`, a BRepFace has
  no sketch), and the step stayed frozen as "a profile of this feature could not be read in
  Fusion". The data is there (a point on the face, its body): the faces are extruded first,
  then the profiles, with the same extent and operation; the faces' extrude is tried the other
  way too, as SolidCraft takes a face's own side, and the profiles alone last (a face that is
  the same region as the feature's profiles adds nothing). Golden case FaceAndProfile.

- An extrude whose profile plane (Fusion's `startExtent.profilePlane`) lies off its sketch's
  plane along the normal starts that far from the sketch (17 Dec): the timeline has a sketch as
  it ended up, and one moved onto another plane after the extrude is drawn there (a disc came
  out 120 mm below Fusion's). It is the last way tried, after the extrude as written: on a
  sketch attached to a face the planes can differ while the extrude as written is right (a
  0.4 mm emboss matched its step either way, and only the end showed the offset one wrong).
  Golden case SketchMovedLater.

- A step Fusion itself marks as failed (schema 28 `health` "error", a red step in its timeline)
  that left its bodies exactly as they were (name, volume, extent and face count of each) is
  carried as a stated no-op (17 Dec): "Fusion's own feature failed: <its message>; it changed
  nothing". It is checked like any step, the rebuild's bodies against Fusion's after it, and
  translated as before where that check fails. Such fillets whose edges were lost stayed frozen
  as "no edge geometry captured" (6 steps in 4 designs of the reference library, read again for
  schema 28). A timeline read before schema 28 has no health and is translated as before.
  Golden case FailedFilletNoOp.
- A rectangular pattern leaves out the copies Fusion's own list switches off (schema 28
  `elements`: each copy's transform and `suppressed`), 17 Dec. A copy of the rebuild is the
  element whose transform moves the original by that copy's offset and turns nothing; where the
  elements were not read, or one copy finds no element or several, the copies are guessed from
  the faces the pattern made as before (feature patterns only). The pattern with every copy
  stays the fallback. Golden case GridCopySwitchedOff (a 3 x 2 pattern of pockets, one copy
  off, whose faces were not recorded).
- Split Body with a solid body as its tool (schema 28 `splitting_tool_faces`, 17 Dec):
  SolidCraft cuts with a body's faces (`tool_sheet` "faces", each face by a point) and refuses
  a face that does not cut the body (a peg's end caps outside the block). Tried in turn: the
  tool faces that a face the split made lies on, those whose extent meets the split body's, all
  of them, and one cutting face extended. Golden case SplitByPeg.
- Split Body with a sketch line as its tool splits along the plane through the line and its
  sketch's normal (17 Dec): the line in the model is the tool's schema 28 `world`, else the
  sketch's own line of the same token carried into the model by the sketch's frame (that works
  on schema 27 timelines too). The plane of the faces the split made, where they lie in one, is
  tried after it. A sketch arc or spline as the tool stays frozen. Golden case
  SplitBySketchLine.
- A loft section that lies off its sketch's plane is drawn at its height (schema 28 `z_mm`,
  17 Dec): Fusion lets one sketch hold curves at several heights (projected or intersected from
  elsewhere), and a loft can run from a region at one height to a region at another; the
  rebuild drew every curve flat in the plane and the step stayed frozen as "loft section lies
  off its sketch's plane". The curves at the section's height are drawn in a sketch of their
  own (named after the loft, the sketch and the height) on the plane moved that far along its
  normal, and the section is found among its regions by area and centroid. A section in the
  plane whose region the flat drawing split is drawn the same way from the curves in the plane.
  A sketch read before schema 28 has no heights and is lofted as before. Golden case
  LoftOffPlane.
- Loft end conditions (schema 28 `loft_ends`, 17 Dec): a direction end condition is given to
  solid.loft. Which way Fusion counts its angle is not known, so the readings are ways of their
  own, each checked against Fusion's bodies: ends square to their section (an angle of 0 from
  the normal, or of 90 from the plane) as `continuity` g1, then the angle as `leave` (as it is,
  negated, and both counted from the plane) with the weight as `strength`. Tangent and other end
  conditions stay frozen. On SolidCraft 0.66, a three-section loft of circles with g1 ends came
  within 0.01 % of the volume Fusion had for such a loft of one test design. Golden case
  LoftDirectionEnds.
- An extrude whose profiles all lie at one height above their sketch's plane (schema 28
  `z_mm`) is also tried from a sketch of the curves at that height, drawn on their own as for a
  loft section above (17 Dec), as the last way: drawn flat, such curves split the regions in the
  plane and the extrude took the wrong one, from its profile plane too ("two profile points pick
  the same profile"). Golden case ExtrudeOffPlane.
- The stated no-op above also takes a step whose health says it is suppressed (schema 28
  `health` "suppressed") though the step's own flag read not suppressed, where it changed
  nothing either (17 Dec): on the first schema 28 read the failed fillets this was made for
  read so (3 steps in 2 designs; the rest of them lie after their design's marker, health
  "rolled_back", which says nothing about the step and is not taken). A sketch is drawn as
  before. Golden case FailedFilletNoOp (its second step).
- On the first schema 28 read (17 Dec, SolidCraft 0.66, 15 of the 17 designs read again,
  against a run of the same timelines with params-follow before these changes): 8 steps in 6
  designs that were frozen now rebuild or are carried as checked no-ops (2 lofts off their
  sketch's plane, a loft with direction ends, a split by a solid body, 4 suppressed no-ops); one
  design is now exact, no design changed grade otherwise and none got worse. A split by a sketch line matches
  Fusion when checked alone on Fusion's state before it, but in its design it follows a split
  by a surface body (surface bodies come from Fusion's state files only, not into the rebuild)
  and stays off with the steps after that.
- A join or cut gets the bodies Fusion changed as its targets also where other bodies of the
  design share a name (19 Dec): all names had to be unique, and an assembly repeats them across
  its components (a linked part's "Body1" in each copy), so in the designs with a linked
  assembly of 2,400 bodies no join got its targets. A join into a body that came from Fusion's
  state was then left a body of its own beside it, and a bridge that Fusion joined to two
  bodies (merging them) reached one. The old step check paired such a body and its neighbour
  with Fusion's one body; since the group rule (17 Dec) the steps were refused and frozen,
  which is right for what was built. Now only the names of the bodies the step changed or took
  away must be unique; where a repeated name is among them, no targets, as before. Checked alone
  on Fusion's states before them, such steps of the night set (a bridge joining two bodies, an
  extrude and a cylinder joined to a body, a cut and a join on another) now match Fusion with
  one body. Joins into a body whose Fusion state SolidCraft's check fails (with either STEP
  reader) are refused with their targets and stay frozen, rightly. Golden case
  JoinSharedNames.
- Where no way of a step passes the step check, the way that matched most of Fusion's bodies is
  kept, not the last one tried (19 Dec). Where an earlier step already left the rebuild apart
  from Fusion (a linked component that came without its bodies) every way fails the check, and
  an extrude took its last way, from its profile plane 30 mm off where its first way matched
  its body; the patterns of that body after it found no partner and stayed untranslated. The
  better way is built once more; with no more bodies matched than the last, the last stays as
  before. Golden check "kept way".
- An Offset Faces step that moves flat faces into the body, where the faces end the body along
  their normal, is also tried as a split of the body at the plane the faces move to, the piece
  beyond it taken away (19 Dec), after the ways above and before the plain offset. Moving a flat
  face inward takes away only what lies between its plane and the one it moves to, so where
  nothing of Fusion's body after the step lies beyond that plane (its extent along the normal
  ends there, read for normals along a world axis), the cut is the same solid however the faces
  around meet the moved face; the plane follows the distance. It is a strict way (the volume
  change must be Fusion's). It goes through where SolidCraft refuses the offset and the move ("no
  certified bound", "an edge tolerance over 1 mm" on a converted mesh or an imported state) and
  the extrude cut leaves slanted or curved sides standing beside the face. On SolidCraft 0.66, 8
  quick-set designs with refused Offset Faces steps: 2 steps in 2 designs rebuild that were
  frozen, nothing else changed. Golden case ChamferedPushThroughHole (also rebuilt with the
  distance changed).
- A fillet or chamfer set given a face (Fusion rounds every edge of it) is also tried on points
  along the face's edges, which schema 28 records (`given`), 19 Dec: the set's pick for the face
  is the origin of its surface, on no edge ("no edge at [120, 0, 12]: the nearest edge is
  8.723 mm away"), or one that snaps to the wrong edge ("the edge at ... is smooth"). It is the
  first way after the picks as recorded, so a step that builds today is built as before. On the
  reference library only 3 steps in 2 designs have such sets (17 designs were read at schema
  28), and none of them gains: with the right edges picked, one is refused by the kernel (a
  face narrows to a point at a thread's end, a radius limit with tangent propagation off) and
  two are fillets that changed nothing or next to nothing in Fusion. Golden case
  FilletGivenFace.

- A step SolidCraft's kernel refuses is tried in other ways of writing the same step
  (`kernel_ways`, 19 Dec), after all of its own ways and only when one of them was refused by
  the kernel itself (an SMLib or SmApiBoolean error), not where the body had already failed the
  kernel's check before the step. Such a way is kept only when the step check passes and the
  step changed each body's volume and its number of faces as Fusion's did
  (`faces_change_differs`).
  The first such way: a drilled hole (a depth and a drill point) is cut as the point's cone
  first, then flat-bottomed to the same depth. A drilled hole whose point only just breaks
  through the far side of a wall of a body imported from Fusion's state was refused ("no radial
  sector lies between the faces"); written so, it builds and changes the body's volume as
  Fusion's did (81.02 mm3, within 0.001 mm3) and its faces (+2), checked alone on Fusion's
  state before the step in 2 designs of the night set (1 hole each). On that hole the flat
  hole first and the cone after it, and a cylinder and the cone, were refused; on the 3 holes
  after it in the same body every way tried was refused (the point's cone as a tool body and a
  combine too). Golden check "kernel ways" (the refusal is stood in for: it could not be made
  on an invented shape).
- Tried and dropped (19 Dec): an extrude of a face (Press Pull; 53 of the 57 refused extrudes
  of both sets are such) written as a new body and a combine is refused with the same error in
  each of 4 cases in 2 designs (with target and tool swapped too). As an Offset Face of the
  same faces by the same distance it built in 1 of 16 refused steps in 5 designs of the quick
  set, and that one matched its step's bodies but made one face fewer than Fusion's extrude,
  and a later extrude of a face nearby then cut 0.5 % too much.
- A Shell whose opened faces lie on several bodies (two tubes opened at both ends in one
  feature) is also tried as one shell per body, the faces grouped by the body Fusion names for
  each (19 Dec): Fusion hollows each body on its own, SolidCraft refuses faces on more than one
  body ("shell one body at a time"). It is the last way, after the shell as before. Checked
  alone on Fusion's state before the step: one step of one night-set design matches Fusion
  (both bodies to the volume and face count). Golden case ShellTwoBodies.
- The step check no longer pairs a rebuilt body that has no volume with one of Fusion's solid
  bodies (19 Dec). SolidCraft measures every closed body it builds, so a body without a volume
  is open: a state file read as a shell of 94 of its 96 faces passed the check by its extent
  alone, and the next step failed on it. Golden: "group faces check" (an open shell with a
  cube's extent is not the cube; the closed cube is).
  20 Dec: this holds only where the end result is judged (the final body comparison, a design
  imported as it is, and the choice of STEP reader for it). In the step check such a body is
  nearly always Fusion's own state read open, and refusing it refused the frozen step and every
  step after it: three night-set designs lost their grade. The golden check now also pairs an
  open shell in the step check.

- A fillet that rounds straight edges and curved ones together is also tried as two commands, the
  straight edges first (19 Dec), after the ways tried before: the rim of a window cut through a
  curved wall (two upright edges, two arcs along the wall), on a wall that came in from a Fusion
  STEP state or base feature (tolerance 0.01 mm), is refused in one command ("SMLib's result is
  not a closed solid"; the reports showed the last way's "the fillet is larger than the faces
  beside its edges allow"); rounded one edge at a time or the arcs first it is refused too. The same edges, radii
  and bodies; which edges are straight the cylinder round faces Fusion made say. In 12 big
  designs of one family the step builds on Fusion's state before it with 73 faces as Fusion's and
  its volume (12 steps checked alone; the whole designs are too big to run here), and for two of
  them also on the commands the rebuild makes before it (its first way refused as in the run), within 0.004 mm of Fusion's state after
  the step everywhere (inspect.compare). Golden case WindowRimStraightFirst.

- A step Fusion's API gives no type ("Feature") that moved whole bodies and changed nothing else
  is written as a move of those bodies (20 Dec). Fusion's Move with faces picked instead of
  bodies ("Move Face") is such a step when every face of a body is picked (a sphere has one
  face). The vector is read off Fusion's bodies before and after the step: each body it changed
  has the same volume, area, face count and extent size, its extent shifted by one vector. The
  faces Fusion names as the step's own, shifted back by that vector, must lie on faces of the
  same kind of the rebuilt body before the step, so a body turned half round (same extent, same
  volume, and the step check passes on it) is not taken for a shifted one; then the step is
  checked as any other. On the reference library 3 of the 7 Move Face steps are such moves
  (2 designs of the quick set; one of them now rebuilds without a frozen step). The other 4
  are not: 2 moved faces by nothing Fusion measured (their timeline has no health yet), and
  2 (one step in two copies of one big assembly) moved 2 faces of a body, which needs the
  body's faces before the step (not recorded). Golden cases FacesMovedWhole and
  FacesTurnedNotMoved.
- A primitive (cylinder, box, sphere, torus) is read as a cut or a join, not as a new body,
  where the only bodies Fusion lists after it beyond those before it are surface bodies (20 Dec).
  Fusion records no operation for a primitive; whether it made a body is read from the number of
  bodies before and after it, and the bodies before were counted as solids only, those after
  with surface bodies too. A design with a linked component whose bodies include surface bodies
  (23 of them in one family) then read every cylinder in it as a new body: built beside the body
  it cuts or joins, one body more than Fusion, frozen. On the reference library 153 cylinder
  steps in 11 night-set designs read differently (81 cuts, 72 joins), all of them frozen until
  now; no other primitive step of either set reads differently. Checked alone on Fusion's state
  before each step (SolidCraft 0.68, cadmpeg reader), 10 such steps match Fusion's bodies in
  each of 5 designs checked (2 of 3 in a sixth, smaller one); the others are refused because
  the body they work on, read from Fusion's state, already fails SolidCraft's check (frozen as
  before). Golden case CutBesideSurface.
- A chamfer given a face is also tried on the points of the bevel faces it made, with the rim
  of each hole or boss a bevel lies beside picked on the rim (`_bevel_rim_picks`, 20 Dec). Where
  the extractor recorded only the given face's own point for the set (schema 27: on no edge, "no
  edge at ...", or snapping to one edge of many), the bevel faces are the record of the edges
  Fusion cut: `x.faces`, or for a chamfer of more than 400 faces only their points
  (`face_points`, which no way used before). A bevel point picks its edge, except on the full
  ring a hole's or a boss's rim was bevelled into: Fusion's point of that ring lies on its seam,
  where the cylinder beside it has its own seam, nearer than the rim (d/2 against d/2 times the
  square root of 2), and SolidCraft skips the pick as a smooth edge ("8 edges skipped") and leaves
  the rim sharp. The cylinders Fusion made in earlier steps (axis, radius, box) and the circles of
  earlier sketches give the rims: a bevel point d/2 off such a cylinder lies beside its rim, and a
  point on the rim off the seam picks it (for a sketch circle, whose cylinder's ends are not
  known, both places d/2 either side). It is the last way of an equal-distance chamfer, kept only
  where the step changed each body's volume and its faces as Fusion's did (without the faces
  check, a way that left 4 rims sharp passed the step check at 0.04 % of the volume), and never
  kept unmatched. On the reference library, 3 quick-set designs of one family (a plate chamfered
  on both faces, 496 to 528 bevels, 8 of them rims) had their one frozen step here; on SolidCraft
  0.68 each now builds it with Fusion's volume and faces (frozen 1 -> 0). Their grade stays
  partial-but-matching: each has a fillet suppressed in Fusion, which counts against coverage.
  Golden case ChamferGivenFaceRims (also checked without the rim picks: the hole's rim stays
  sharp and the step does not match).
- Linked designs (20 Dec). A component linked in from another Fusion design (Insert into Current
  Design) arrives as one Occurrence step with all of that design's bodies and no recipe for them;
  the translator could only freeze it. When the run migrates the linked design too, its SolidCraft
  file is now linked in the same way (`component.insert_design`, SolidCraft's own linked component)
  and placed where Fusion had the occurrence at that step, and the step is checked against Fusion's
  bodies like every other; where it does not match it is frozen as before. The linked design is the
  library design with the id a read of schema 29 records (`link`), in older files the one design
  whose name is the component's (unique in the reference library for all 17 linked designs); its
  file is the migrated `.sc` when its own grade is good, else its `.geometry.sc` when that matches,
  else nothing is tried. The placement is the one recorded at the step (schema 29), else the motion
  that carries the linked design's bodies onto Fusion's, fitted as for a pasted copy; where several
  fit only Fusion's last placement of the occurrence is taken. A run with `--all` builds the designs
  others link first, adds a linked design it would leave out, and builds a design again when one it
  links is. The build cache stamps the linked file like an imported one. Golden check "linked
  design" (an invented L bracket linked twice into a plate: once placed by the record at its step,
  its last placement being elsewhere, once found by name and placed by its last placement).
  On SolidCraft 0.68 (quick set, with the linked designs built in the same run): designs 19 and 133
  go from exact with 1 frozen step to exact, design 164 from 3 frozen steps to 2; design 57 keeps
  its frozen step (the linked design has a surface body besides its solids, which the step check
  counts as a body Fusion does not have; the step is frozen as before). Night set, each linked step
  checked alone (the linked design's file linked in and compared with the bodies Fusion placed):
  8 more steps match (5 designs; 4 of them had no state and stayed untranslated); 12 steps of 12
  designs link a part that fits two ways turned and wait for a read of schema 29; the rest link a
  design whose own migration does not match (2 big boards) or that has surface bodies (2 steps).
- A pasted copy of a component (another occurrence of a component the design has) takes its motion
  from where Fusion had this occurrence and its component's others right after the step, when a
  read of schema 29 recorded it (`placement_at_step`), before fitting it to the bodies (20 Dec).
  Golden case CopyPlacedAtStep (the bracket copied turned 37 degrees and dragged elsewhere later).
- ExtractTimeline schema 29 (20 Dec): for a linked occurrence the design it comes from (`link`: the
  DocumentReference's DataFile id, the version linked, the latest version, whether it is out of date;
  the old `ref_id`/`ref_name` read properties a DocumentReference does not have, so no file held it),
  and for every Occurrence step its placement and its component's other placements read with the
  marker just after the step (`placement_at_step`). Read again only for designs that place a linked
  design or a component again (`concerns_29`, the rule `f2s_buckets.placements_wanted`);
  `next_pass.py --schema-pass` lists exactly those for a night-loop list run (`--also` adds others).
  A list run (`SELECT = "list"`) now reads every listed design an older schema wrote, also where
  `still_current` would keep it: the night loop already counted such a design as work, and a list
  that names it means to have it read.
- Steps switched off in Fusion (suppressed in its timeline) are translated and switched off in the
  rebuild as well (`timeline.suppress`), so the SolidCraft history has the step where Fusion has it,
  off, ready to be switched on (20 Dec, owner's decision; `_switched_off`). Until now such a step was
  left out (`skipped`), and a design with one stayed partial-but-matching however well the rest
  matched. The step is written by its own handler on the model as it stands before it; that must
  build (a feature that fails is refused; an engine warning is kept and reported as
  `on_state_warning`, and a pattern of a feature that is itself switched off, which builds "nothing
  to copy", is built once more with the switched-off steps before it on, `built_on_with`). Then the
  features it made are switched off and the model must match Fusion's bodies after the step, the
  normal lockstep check. The step counts as translated and is marked `switched_off: true,
  on_state_checked: false`; the report counts them (`steps_switched_off`). What the step makes when
  it is switched on is not checked against Fusion and cannot be: Fusion never computed it (its
  `x.faces` is empty for every switched-off step). Where the step cannot be written, does not build,
  or does not match switched off, it is left out as before, the script unchanged, and the reason is
  in `switch_off_failed`. Steps whose Fusion health says suppressed or error with the flag off stay
  carried as before (`_failed_no_op`). What the extractor records for a switched-off step: its
  inputs (profiles, distances and start of an extrude, a hole's position face and point, a
  pattern's source features, count and elements, an offset's faces, a move's transform and bodies,
  a fillet's edges read with the timeline rolled back, a pipe's path) and the bodies before and
  after; no faces it made. On SolidCraft 0.68 (quick set, the 8 designs with switched-off steps,
  13 such steps): 10 are now translated and switched off; designs 181, 204, 205 and 206 go from
  partial-but-matching to exact, 113 and 168 to exact-with-frozen-steps, 115 gains 3 steps and 114
  one (both stay partial-but-matching: a pipe along a fitted spline, whose curve gets no id in the
  rebuilt sketch, and a text whose outline the extractor read as one unread Curve3DVector, are
  left out as before). No other step and no volume changed. One switched-off text cut builds with
  SolidCraft's warning that it removes no material (its sketch lies on the body's bottom face and
  it points away from the body). Golden cases SwitchedOffRound (a plate's fillet switched off;
  switched on again it rounds the plate) and SwitchedOffTooBig (a fillet SolidCraft refuses stays
  left out); MarkerAfterSuppressed now translates its suppressed fillet (4 steps, not 3).
- Copies inside another occurrence placed by the matrices at their step (22 Dec). A component
  placed again inside a sub-assembly (a screw, a bearing, a whole roller set copied within a
  frame) took no motion from `placement_at_step`: the step's own `transform` is its placement in
  its parent component, and the component's other placements are listed from the design's top
  (`allOccurrencesByComponent`, full paths like "A:1+B:1+C:3", matrices in the design's space),
  which the copy skipped as nested. The occurrence's own entry among them is the one path that
  ends in its name; that matrix against each other one gives the motion, checked as before (each
  new body carried onto a body of the design). For a turn that is not along the world axes the box
  Fusion measured must lie inside the turned box of the source (the box of a turned body is
  smaller than the turned box of its box, so the old equal-box test refused every such copy:
  "no one motion carries bodies the design has onto the new ones"); centre of mass and pick point
  are held as before, and the step check after the step is unchanged. Fitting to the bodies stays
  the fallback, and an occurrence at the top tries the top placements first as before. Night set
  on SolidCraft 0.68: 532 Occurrence steps of designs 40, 42 and 199 (170, 170, 192) now find their motion at the
  step (only these three designs change; no other design's copy steps change); every copy whose
  source could be read alone from a Fusion state (122 in 40, 122 in 42, 152 in 199) was moved by
  that motion and matched Fusion's new bodies. Design 40 run alone: 295 -> 418 steps translated,
  17 -> 98 steps matching Fusion, volume drift 4.8 % -> 2.4 %, still volume-mismatch (the first
  difference is now a bearing cage read from a Fusion state 0.6 % off, a reader matter; the 22
  copy steps still without a recipe copy that cage). Design 42 alone, the same: 306 -> 429, 17 -> 98
  matching, drift 4.8 % -> 2.4 %. Design
  199 run alone: 409 -> 482 steps translated, frozen 1 -> 0, every step checked matches Fusion
  (162 of 410 -> 482 of 482), drift 5.4 % -> 1.6 %; still volume-mismatch: its last 9 steps model
  on a body inserted from a Fusion state that SMLib's check fails, and have no state of their
  own yet (`state-wanted.json` asks for them). Golden
  case CopyNestedAtStep (the bracket copied into a frame 10 mm up, turned 37 degrees, with
  Fusion's own box of the turned bracket; without the change the step is untranslated).
- A body Fusion has as a solid that came in open from one of its STEP files (no volume) is sewn
  closed at the end of the script (22 Dec, `repair_open_bodies`). Since 19 Dec such a body never
  stands for a Fusion solid in the judgement of the end result, and designs whose every step
  matched lost their grade to it. Both of SolidCraft 0.68's readers leave a body open when one of
  Fusion's faces is a sliver they cannot read (a strip 0.004 mm wide on a fillet of 0.1 mm, "loop
  encloses no (u, v) area"); the faces beside it then have edges within a few thousandths of a
  millimetre of each other. `body.repair` with a gap of 0.01 mm (the tolerance Fusion writes its
  STEP files with) sews them and adds no face: the 990-face bodies of a linked board come out at
  2,638.3151 mm3 for Fusion's 2,638.3149. A repair is kept only where its body comes out closed,
  pairs with its Fusion solid under the end-result rule, and every other body measures as before.
  One SolidCraft refuses is left out: where the free edges bound a hole a face is missing, and
  patching one in (`patch_holes`) would be geometry Fusion does not have; that body stays open and
  the grade says so. Only bodies with a name of their own, at most 8, in at most 4 builds; at the
  end of the script (not with a rolled-back marker), so every step and its check are built exactly
  as before. A design imported as is first tries the fast reader's reading with its open bodies
  sewn, then the default reader as before (the default reader measures another body of the same
  file 0.36 % off Fusion's). The other reader is no way out here: no body that one reader leaves
  open is read closed by the other. On SolidCraft 0.68: night-set design 69 goes from volume
  mismatch to imported as is (1,092 of 1,092 bodies), 162 from volume mismatch to exact with
  frozen steps (67 translated, 5 frozen, as before; volume 0.93 % off before, 0.02 % now: one
  body of 1,078 faces sewn; two of 1,057 faces, 63 mm3 each, stay open, so its bodies do not all
  pair under the end-result rule and the grade comes from the total volume alone, as the grading
  has it for every design within 0.1 %); quick-set design 163 from
  volume mismatch to imported as is (its one body 0.04 % under Fusion's after sewing, 152 of 154
  faces). Designs 89 and 90 checked alone: their scripts of the night run with the two sewn
  bodies at the end build no open body and come within 0.005 % of Fusion's volume (0.36 %
  before), which is exact with frozen steps. A whole run of 89 with 69 (which it links) was
  stopped after 90 minutes: with 69 now matching, its step 138 can link 69's migrated file
  instead of freezing it, and everything after that step was built anew; that is not measured.
  Unchanged (the repair refused): 73, 160, 195, 196, 200 (free edges around holes, or SMLib's stitch
  refusing a 1,057-face body). Golden check "open state body": OpenShellSewn (a box's state written
  as an open shell whose top face stops 0.004 mm short of the wall it meets, sewn closed to its
  6,000 mm3) and OpenShellHole (the same box without its top face: the repair refused, nothing
  patched, the design not matching). The sliver face itself could not be written as an invented
  file: both readers heal every one written by hand (flat and on a cylinder, convex and concave,
  0.004 mm wide and of no width, as a strip, a lens and a bump).
