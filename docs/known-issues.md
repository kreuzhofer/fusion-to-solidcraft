# Known issues

What still keeps steps from being rebuilt from their history, as measured on one library of
about 200 designs. Counts only; no design data. "Steps" are timeline steps that end up frozen
(their result taken from Fusion's STEP state) or left out. Measured 2026-12-17/18 with the
translator on branch `params-follow`, extractor schema 28, SolidCraft 0.66.0 unless said otherwise.
Quick set: 186 designs, 2,129 steps. Night set: 28 big designs, 3,777 steps.

Where a step is refused, the translator freezes it and the steps around it stay editable. Nothing
here is hidden by a looser check: every number is the lockstep check against Fusion's bodies.

## 1. SolidCraft kernel (SMLib) refuses a step Fusion builds

The largest group. Not fixable in the translator except by finding another way to write the
same step (see "Workarounds" at the end).

| Refusal | Quick set (steps) | Night set (steps) | Upstream tickets that look related |
|---|---|---|---|
| Boolean in an extrude cut or join (`SmApiBoolean`: "wrong sector", "no radial sector", "certified vertex gaps", "intersection loop left open", "faces that bound no material", "not a closed solid") | 52 | 13 | many near-coincidence tickets, e.g. #27209, #33496, #33591, #32811, #30928, #22139, #32209 |
| Boolean in a combine (join, cut) | 21 | – | same family; #24466 ("0 nearest points", closed 2026-12-16, still fails on 0.67) |
| Boolean in a split body | 9 | – | #18501 (split of a mesh-converted body) |
| Boolean in a hole | 2 | ~40 ("no radial sector", "loop left open") | none for holes specifically |
| Fillet "larger than the faces beside its edges allow" | 15 (+16 other fillet refusals) | ~38 | #20515 (open, same message); #22152 closed |
| Chamfer "larger than the faces beside its edges allow" | 3 | ~18 | same family as #20515 |
| Offset Face: "no room could be shown inside the body" | 2 | 24 | none found (#17122 is another case) |
| Offset Face: "no certified bound" | 3 | 4 | #21522 (open) |
| Offset Face: "a blend on a moved face …" | 2 | 12 | #16276 (open), #22810 (closed) |
| Offset Face: "port invariant … a defect to report" | – | 2 | #25317, #17598 (both closed: came back) |
| Delete Face refused | – | 2 | #25617, #34472, #5182 (open) |
| Shell, draft, sweep, mirror, other | ~10 | – | – |

Eleven small repros of the boolean refusals (bodies converted from a noisy generated mesh, then
an extrude cut, a join or a hole) are kept outside the repository. All eleven fail the same way
on 0.66.0, 0.67.0 and 0.68.0.

## 2. SolidCraft versions

- **0.67.0** (2026-12-17) against 0.66.0 on the quick set: exact 51 → 52, frozen steps 307 → 310.
  One fillet "larger than" case and one Offset Face now build. One design loses 5 steps: 0.67
  refuses to build on a body imported from a Fusion STEP state whose edge or vertex tolerance is
  over 1 mm ("not supported yet: an edge tolerance over 1 mm in SMLib"), which 0.66 accepted. The
  golden suite passes on 0.67. The toolkit stays on 0.66 for measuring until a release is better
  overall.
- **0.68.0** (2026-12-19) against 0.66.0 on the quick set, same translator: exact 51 → 52,
  volume mismatch 10 → 9, translated steps 1762 → 1769, frozen steps 296 → 294, no design worse
  and none with fewer translated steps. The gains: one design whose Offset Face steps 0.66
  refused now builds (5 steps), plus one Offset Face and one fillet elsewhere. The eleven kernel
  repros fail as before; the golden suite passes. Correction (20 Dec): the 0.67 loss of 5 steps
  is still there on 0.68 (vertex tolerance over 1 mm on a body from a Fusion state); in that first
  comparison the design had already diverged for another reason, which hid it. Measured with the
  translator of 20 Dec, quick set on 0.68: exact 52, frozen steps 308.
- **0.77.0: an open session and a build from nothing can differ.** On one design `solid.transform_face`
  succeeds when the body was measured just before and is refused otherwise ("two of its edges would
  lie on each other"), with the same commands. The translator works around it (CHANGES, "clean
  build"); the step falls back to Fusion's state.
- **STEP import speed:** the default STEP reader of 0.62 to 0.67 is several times slower than 0.59's
  (a 6 MB file: 88 s on 0.59, over 300 s on 0.66). The `cadmpeg` reader takes 6 s; in 2 of 30
  files it gives open shells. The translator's `--step-reader cadmpeg` checks every import and
  falls back to the default reader. No upstream ticket found.
- **0.66 vs 0.59 measuring:** some frozen Fusion states measure about 1 % off on 0.66 where 0.59
  matched, so a fallback to Fusion's state is refused and later steps are lost (one design in the
  night set, 2 steps).
- **Fusion solids that come in as open shells:** some of Fusion's STEP files (final shapes and
  states) are read by both SolidCraft readers as open bodies with no volume, though Fusion has
  them as solids. Stitch does not close them: the files leave gaps between faces of up to
  0.34 mm, and SMLib's check refuses the result. Until 19 Dec the step check paired such an open
  body with Fusion's solid by its extent alone; since then it does not, so on the quick set 4
  designs went from "imported as is" to "volume mismatch" and 1 design from "exact with frozen
  steps" to "volume mismatch" (its first step is such a body). Those grades had not been
  measured; the new ones are.
  22 Dec, what each such body is (SolidCraft 0.68, both readers, `body.repair` tried on each):
  - a sliver face (a strip 0.004 mm wide on a fillet of 0.1 mm, or a loop that "encloses no
    (u, v) area") is left out and its neighbours' edges lie within a few thousandths of a
    millimetre: `body.repair` sews them closed with Fusion's volume (2 bodies of 990 faces in a
    linked board, 1 of 1,078 in a bought part). The translator now does
    that at the end of the script (`repair_open_bodies`, CHANGES).
  - a face is left out because the file itself disagrees by far more than its tolerance (an
    edge's vertex 1.42 mm off its curve in a base feature, pcurves that fail on 2 of 96 faces):
    the free edges bound a hole, the repair is refused, and patching a face in would be
    geometry Fusion does not have, or the sewn body is still open. The grade stays "volume
    mismatch" (quick-set design 73 from its first step on; designs 195, 196, 200).
  - a bought part's body of 1,057 faces of which 11 are left out: SMLib's stitch refuses ("SMLib
    cannot build this exactly") at every gap from 0.01 to 1 mm, with and without patches; the
    other reader does not import it at all. An engine limit (designs 160 and 162; the derived
    copy in 162 and its source 160 have the same two bodies).

## 3. Fusion does not give the data

- **Mesh features** (Base Mesh Feature and other mesh steps: "no mapping for Feature yet"):
  31 steps in 12 designs of the quick set, 121 steps in 4 designs of the night set. Mesh bodies
  are not in Fusion's STEP states either.
- **Sketches with no readable curves** (sections of mesh bodies): the API returns no geometry.
- **Steps after the rollback marker** come out as `rolled_back`.
- **Surface-body split tools**: no state file for the tool body.
- **Designs with more than 300 steps** are not read again for schema 28 (it would take hours
  each); they keep their schema-27 data (`CONCERNS_28_MAX_STEPS` in the extractor).
- **Components with bodies and no recipe** (night set: about 360 steps, most of them in a few big
  assemblies). Counted on 20 Dec: 45 of the 411 such steps of both sets are linked designs (22
  designs); the other 363 (3 big assemblies of imported parts) are a component placed again whose
  motion could not be fitted ("no one motion", "several motions") or whose first placement is not
  in the rebuild. Linked designs are now linked in again when the run migrates them (every linked
  design of the reference library is in it). Schema 29 records which design and version is linked
  and where each occurrence stood right after its step; until a design is read with it, a linked
  single-body part that looks the same turned stays frozen, and a copy is fitted as before.

## 4. Translator gaps (ours)

- A step translated with **zero commands** is not lockstep-checked.
- **Face counts** are compared only for grouped bodies; a coil thread has many more faces than
  Fusion's and still passes on volume.
- **Loft end conditions:** Fusion's end weights are read (schema 28) but not carried.
- **Mirror and pattern copies:** a copy whose transform Fusion does not report stays unplaced.
- **Offset Face "no face at [x, y, z]"** (about 20 steps in the night set): not the pick. In the
  two designs with most of them, each such step works on a face that an earlier step on the same
  body should have made or moved there: mostly chains of Press Pulls on one face whose first one
  was refused, their heads after Delete Face steps read before schema 28 (no faces recorded).
  In the quick set the one case is the face of a split that follows a refused step with no state
  file. Fixing the pick would build another solid; the steps before it have to build first.
- **Assembly steps** without a mapping: Rigid Group, As-built Joint (night set, 14 steps each).

## Workarounds that are open

- **Another way to write a refused step.** The translator already tries several ways for some
  steps (`detail["fallbacks"]`). For kernel refusals the same could be done: an extrude cut as a
  separate tool body and a combine; a combine one tool at a time or in another order; a fillet
  without tangent propagation or split into groups of edges; a hole as a sketch and a cut. Every
  way is kept only if the lockstep check passes.
- **Mesh bodies from Fusion:** the extractor could export mesh bodies as STL per step, and the
  translator insert them as meshes, so the steps around them stay editable. Needs an
  extraction pass.
