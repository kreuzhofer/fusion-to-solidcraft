# Results: 215 Fusion designs through three routes

Run 2026-12-12/13 on one Windows 11 machine, one process at a time.

| Route | Version | What it does with an `.f3d` |
|---|---|---|
| MitCAD | 0.84.0, automatic update off | `mitcad-cli import-f3d --time-limit 900`; replays the timeline and, where its result differs from the file, takes the file's stored bodies ("fallback") |
| MitCAD, history only | same | the same with `--no-fallback`: only what its replay builds |
| Dutchman | 0.5.1 (converter; targets SolidCraft 0.52) | `dutchman convert --verify-timeout 900`; maps features until the first it cannot, the rest is the stored final shape |
| Our toolkit | translator (current code, origin/main ab6bd5a) on SolidCraft 0.59.0, rebuilt 2026-12-15 | Fusion timeline → SolidCraft command script; steps it cannot translate are "frozen" (Fusion's STEP state imported). Measured twice: the script (what its grade measured) and the `.sc` file a user opens |

Design numbers are positions in the sorted list of design paths (as in the toolkit's
`grades-0.59.json`); names stay outside the repository.

## How a result is judged

Every route is compared with **Fusion's own geometry**, not with the other routes:

- **Per body** (188 designs): each body of Fusion's STEP export (the visible solids of the final
  state, every placed copy) must have a body in the route's result with the same volume and area to
  within 0.1 % (1e-3), matched by geometry. Without hidden bodies in Fusion, the route may not have
  extra visible solids either. The STEP export is measured by SolidCraft, and it is used only when
  its body count equals Fusion's solid count and its totals agree with Fusion's figures within
  1e-3 (184 designs). For 4 designs (43, 48, 60, 108) the count is right but the totals differ from
  Fusion's figure by 0.2–0.65 %; MitCAD's kernel (OCCT) agrees with the STEP export, not with
  Fusion's figure, so these are judged against the STEP export.
- **Totals** (15 designs): where the STEP export cannot serve (it splits multi-lump bodies, or
  SolidCraft cannot measure some of its bodies): solid count, volume and area against Fusion's
  figures, within 1e-3.
- **Not judged** (12): 9 designs have no solid in Fusion at all (1, 74–78, 80, 81, 184), and 3
  have hidden bodies with no usable STEP reference (83, 103, 189).

How we got here: a first pass compared against the timeline's last step and counted MitCAD's
bodies per component. Both were wrong (the timeline covers the root component only; assemblies
place components many times). That pass gave misleading numbers and is not used; see LOG
2026-12-13.

## Does the result match Fusion? (203 designs judged)

| | MitCAD | MitCAD, history only | Dutchman 0.5.1 | toolkit, as graded | toolkit, as delivered |
|---|---|---|---|---|---|
| **matches** | **192** | **114** | **165** | **175** | **175** |
| differs | 11 | 89 | 35 | 28 | 27 |
| no result | 0 | 0 | 3 | 0 | 1 |

The toolkit's first 0.59 run used translator code 33 commits behind and gave 171 for both. The
rebuild with current code matches in 4 more designs (31, 143, 203, 211) and in none fewer
(LOG 2026-12-15).

By the toolkit's own 0.59 grade (matches / designs judged in that group):

| toolkit grade | judged | MitCAD | MitCAD, history only | Dutchman | toolkit, as graded | toolkit, as delivered |
|---|---|---|---|---|---|---|
| exact | 32 | 32 | 27 | 29 | 29 | 29 |
| exact-with-frozen-steps | 95 | 93 | 69 | 83 | 89 | 89 |
| partial-but-matching | 17 | 13 | 11 | 14 | 15 | 15 |
| imported-as-is | 44 | 43 | 1 | 32 | 37 | 37 |
| volume-mismatch | 15 | 11 | 6 | 7 | 5 | 5 |

Where only one route misses (the other two match):

- only MitCAD (3): 39, 115, 122
- only Dutchman (20): 3, 37, 49, 54, 57, 63, 70, 71, 73, 88, 111, 128, 129, 133, 134, 145, 146, 154, 169, 195
- only the toolkit's `.sc` (12): 22, 40, 42, 51, 101, 110, 140, 142, 160, 162, 163, 178
- all three miss: 68, 72 (large assemblies judged by totals)

Of the toolkit's grades, 3 "exact" and 6 "exact-with-frozen-steps" designs do **not** match Fusion
under this per-body check (the toolkit's own check is looser: it pairs bodies within 0.2–0.5 % and
did not always check the body count; LOG 2026-12-10).

## How much of the history comes across?

A matching shape can come from stored geometry. This is the second half of the comparison.

**History alone reproduces Fusion's result** (no stored bodies, no frozen steps):

| MitCAD, history only | Dutchman, full history | toolkit, "exact" (no frozen step) |
|---|---|---|
| **114** of 203 | 9 | 29 |

The three count features differently, so the totals below are not directly comparable:

- **MitCAD** (6,003 timeline items over 215 designs; 1,172 carry no geometry: groups, component
  placements, occurrences): normal run 4,221 parametric, 62 partial (fixed construction planes and
  points), 357 fallback, 1,363 skipped. History only: 3,830 parametric, 85 partial, 2,088 skipped.
  Per design: replay matches the file in 53, stored bodies replace part of the replay in 96, the
  design has no replayable timeline in 55, replay differs in 11.
- **Dutchman**: 1,161 of 4,626 features rebuilt. Mode per design: full history 10, partial history
  79 (stops at the first feature it cannot map), import of the final shape 122, no output 4.
- **Toolkit** (5,913 timeline steps): 3,216 became SolidCraft features, 384 construction steps are
  carried by the features that use them, 1,595 frozen. 33 `.sc` files are only partially
  replayable (`sc_partial`), 1 could not be saved.

## Run time (wall clock, this machine)

| | total | median per design | 90th percentile | longest |
|---|---|---|---|---|
| MitCAD | 3.2 h | 2.1 s | 184 s | 1,760 s |
| MitCAD, history only | 2.8 h | 1.9 s | 152 s | 1,755 s |
| Dutchman | 1.9 h | 4.5 s | 89 s | 637 s |
| Toolkit | many hours (not measured per design here) | | | design 101: 94 min, 102: 107 min |

The toolkit's time includes checking every step against Fusion's state (lockstep) and a final
verify, which the others do not do. Designs 91, 95 and 99 were timed while the other session ran
two minutes of light SolidCraft checks.

## What this does and does not show

- **MitCAD's claim holds for this hub, with a qualification.** It opens every design, its shape
  matches Fusion in 192 of 203, and its own replay without stored bodies reproduces 114. Where it
  cannot replay a feature it uses the stored bodies and says so per item.
- **History replay is where the routes differ most.** MitCAD's replay alone reproduces about four
  times as many designs as our toolkit's fully translated ones, and Dutchman mostly imports the
  final shape.
- **Our toolkit has documented gaps** (LOG 2026-12-10/13): stale or partial `.sc` files, a missing
  body-count check, and a pairing tolerance too loose to see 0.1–0.2 % per-body errors. The first
  0.59 run used translator code 33 commits behind; rebuilt with current code it matches in 175
  instead of 171; against the 0.41 run only design 51 got a worse grade (a SolidCraft 0.59
  issue).
- **Editing is the weak spot for every route** (next section): after a parameter change MitCAD
  gives Fusion's part in 5 of 18 checked changes (history only) or 4 (normal import); the toolkit
  and Dutchman in none.
- **Dutchman** targets SolidCraft 0.52 and is run against 0.59.0. In 20 judged designs its output
  holds bodies SolidCraft 0.59.0 cannot measure; 16 of its 38 misses are among them, so part of its
  shortfall may be a version mismatch rather than its import.

Raw data: `~/cad/mitcad-compare/all/` (`results.jsonl`, `rejudged.json`, `final.json`, cached body
lists in `bodies/`); scripts `run_all.py`, `rejudge.py`, `final.py` beside it.

## Does the history follow a parameter change? (2026-12-14)

The 10 designs with user parameters, 20 changes, one parameter at a time, on every route (MitCAD
`import-f3d --set`, SolidCraft `eval --param`). Referee: Fusion itself. `fusion_param_probe` imports
the .f3d as an unsaved document, applies the change, exports STEP and closes without saving. For
designs 57, 133 and 162, which Fusion will not open from a local file ("external references"),
`fusion_param_probe_hub` opens the same version from the hub (versions checked), read only, and
closes without saving. For all 10 designs, Fusion's unchanged result matches the original
reference body for body. Both changes in design 57 leave Fusion's part unchanged (the parameters
drive nothing in it), so they test nothing and are not counted: 18 changes remain. Designs with
hidden bodies are judged as in the main run (extra hidden route bodies allowed).

| Of 18 changes | gives Fusion's changed part | follows the change but wrong | does not change | no result |
|---|---|---|---|---|
| MitCAD, normal import | **4** | 10 | 4 | 0 |
| MitCAD, history only | **5** | 11 | 2 | 0 |
| Toolkit (script) | 0 | 0 | 17 | 1 |
| Toolkit (`.sc`) | 0 | 0 | 18 | 0 |
| Dutchman | 0 | 1 | 10 | 7 |

- **MitCAD** right: designs 207 (both changes), 208 (both, history only), 203 (one) and 133
  (normal import only). In 208 the normal import keeps the file's stored bodies for a fallback step, so the part does not change;
  the history-only import does follow and matches. Elsewhere the change reaches the shape but the
  result is off by 0.6 to 80 % in volume (history only), often with 4 to 16 features that
  fail after the change where Fusion's own timeline has none or one.
- **Toolkit:** its features carry plain numbers, not the parameters, so nothing follows; in 207 the
  one referenced parameter breaks the rebuild (a hole's pick point is no longer on a face).
- **Dutchman:** the parameter is missing from its file (66, 162: 5 changes) or the change is refused ("would
  flip the sketch over", 204, 205); the one change its file follows (206) gives a wrong part.
- **Fusion's own failures:** a chamfer fails in Fusion too after three of the changes (204 and 206),
  so some of these parts are also broken in Fusion.
- Small sample, user-parameter designs only. Changes of sketch dimensions (d1, d2, ...) were not
  tested: the toolkit does not carry them at all.

Raw data: `~/cad/mitcad-compare/param/` (`cases.json`, `results.jsonl`, `judged.json`, Fusion
exports in `fusion/`); scripts `param_test.py`, `fusion_param_probe/` and
`fusion_param_probe_hub/`.

## Wider test: sketch dimensions (2026-12-14)

40 more designs (`param2_select.py`: trusted STEP reference, no hidden bodies, MitCAD import under
60 s, spread evenly over the 46 that qualify). In each, the first sketch dimension with a plain
number is raised by 20 % (e.g. `d1` 34 → 40.8 mm). Referee: Fusion (`fusion_param_probe2`, all 40
from the local .f3d, nothing saved). For all 40, Fusion's unchanged export matches the original
reference. Not counted: 6 changes leave Fusion's part unchanged, and in 2 Fusion drops the body
(an empty export, no error shown). That leaves 32. In 5 of them Fusion itself has features that
fail after the change.

| Of 27 changes Fusion makes cleanly | gives Fusion's changed part | follows but wrong | does not change | no result |
|---|---|---|---|---|
| MitCAD, normal import | **8** | 10 | 9 | 0 |
| MitCAD, history only | **8** | 10 | 9 | 0 |
| Dutchman | 3 | 2 | 19 | 3 |
| Toolkit | 0 | – | – | 27: the dimension is not carried |

- The 5 changes where Fusion's own features fail: no route gives Fusion's part (MitCAD 3 wrong,
  2 unchanged).
- **MitCAD** imports the sketch dimensions under Fusion's names and follows most of them, but more
  than a third of its results differ from Fusion. A third of the changes do not reach its part.
- **Dutchman** carries Fusion's sketch dimensions under their names in its history mode (`d1` =
  16.5 mm as in Fusion). Its 3 right results are genuine; in import mode nothing follows.
- **Toolkit:** the scripts declare no sketch dimensions, so `--param d1` is refused. The delivered
  `.sc` does accept `d1`, but that is SolidCraft's own name for one of its feature inputs, not
  Fusion's dimension. The part then changes by +42 % where Fusion's changes by +8 %, and in one
  case by +20,791 %. So those are not counted as "follows". A fix has to keep Fusion's names.
- Together with the user-parameter test, MitCAD gives Fusion's changed part in 13 of 42 clean
  changes (history only; 5 of 15 and 8 of 27); Dutchman in 3; the toolkit in none.

Raw data: `~/cad/mitcad-compare/param2/` (same layout as `param/`); `fusion_param_probe2/`.
