# Log

Newest entry at the end. Times are local (CET).

## 2026-12-09

- **Why:** comments under the migration video mentioned MitCAD's `.f3d` import with history several
  times. We decided to test it on the same 215 designs and document everything for a follow-up video.
- **Fact check** of "F3D import was tried for SolidCraft and not merged": three direct attempts
  (#1613, #1709, #12088) and one API-based one (#1410), none merged; reasons in
  [`01-background.md`](01-background.md).
- **MitCAD installed:** v0.84.0 for Windows x64, `mitcad-0.84.0-windows-x64.exe` (NSIS installer,
  not code-signed). SHA-256 `ab02a1cf87e3b6de606bde9535d183c8004a807cb1f0084c8c100b3078974aaa`,
  matching the release's `update-manifest.json`. Installed silently for the current user to
  `%LOCALAPPDATA%\Programs\Mitcad`. `mitcad-cli --version` prints `mitcad-cli 0.84.0`.
- **Inputs found:** 215 `.f3d` files and `manifest.json` under `~/cad/fusion-export`.
- **Method drafted:** [`03-method.md`](03-method.md).
- **Research started** on SolidCraft's latest release and its plugin system (architecture,
  distribution, plans): [`02-solidcraft-state.md`](02-solidcraft-state.md).
- **MitCAD's import options read** (`mitcad-cli` usage): per-item outcome parametric / partial /
  fallback / skipped, `--set` for the parameter test, and `--time-limit` turning remaining items
  into fallbacks. Added to [`03-method.md`](03-method.md).
- **Research done** (three parallel research passes, then spot checks): SolidCraft v0.59.0, the
  plugin system, the Workshop. Written up in [`02-solidcraft-state.md`](02-solidcraft-state.md).
- **Surprise:** F3D importer plugins for SolidCraft exist. Dutchman v0.5.1 is on SolidCraft's own
  Workshop (checked: Workshop index sequence 542 lists it, all 105 items "unverified"). Earlier the
  same day we had said in conversation that no marketplace existed; that was wrong, the Workshop
  site is live (only the in-app browser is still a PR).
- **Found:** the SolidCraft on the test machine is 0.41.0 (`C:\Program Files\SolidCraft`), too old
  for plugins (Dutchman needs ≥ 0.52.0). This toolkit's results so far were made with 0.41.0.
- **Open decisions:** add SolidCraft + Dutchman as a third route; upgrade SolidCraft to 0.59.0, and
  whether to rerun this toolkit on 0.59.0 for a like-for-like table.
- **Decided** (owner): Dutchman becomes part of the research and of the tests: three routes, see
  [`03-method.md`](03-method.md). SolidCraft is being upgraded to 0.59.0 by the owner.
- **Dutchman downloaded:** `dutchman-plugin-0.5.1.zip` (released 2026-12-06), SHA-256
  `1eee94040bf0254b29f407d06c1ff7d04b564aa0a3b1ec0433bfebeb7198dfdf`, matching GitHub's digest.
  Not installed yet. Manifest: importer for f3d, f3z, ipt, iam, sldprt, sldasm, par, psm, asm, fcstd,
  onshapebundle; permission `input_folder` (reads the folder beside the file) only; asks for
  2048 MiB memory and a 300 s deadline (importers are unlimited since SolidCraft 0.52 anyway).
- **Found:** Dutchman 0.5.1 supports SolidCraft 0.52–0.55 and targets 0.52; 0.58 support came after
  it. On 0.59.0 it runs outside its stated range. Recorded as a handicap in the method.
- **Set up for the trial:**
  - SolidCraft 0.59.0 installed by the owner (`solidcraft-cli 0.59.0`).
  - Dutchman plugin 0.5.1 installed headless with `solidcraft-cli exec --keep-plugin-approvals
    plugin.install` (dry run first; approval `62629bf9…`, archive `1eee9404…`), into
    `%LOCALAPPDATA%\SolidCraft\plugins\dutchman`, with approvals shared with the desktop app.
  - Standalone Dutchman converter 0.5.1 (`dutchman-0.5.1-x86_64-pc-windows-msvc.zip`, SHA-256
    `a539064c…`, matching GitHub's digest) unpacked to `%LOCALAPPDATA%\Programs`.
  - MitCAD automatic update switched off (registry `HKCU\Software\Mitcad\Mitcad\updates\automatic`
    = `false`). SolidCraft never updates itself without asking (its update guide), so nothing to
    switch off there; the Dutchman plugin was installed from a file, so it has no update source.
- **Trial on 8 designs** (picked with seed 20261209 across this toolkit's grades: 2 exact,
  2 exact-with-frozen-steps, 1 partial-but-matching, 1 imported-as-is, 2 volume-mismatch; 4–43
  steps; the number-to-name mapping is in `~/cad/mitcad-compare/trial-designs.json`).
  - MitCAD: `import-f3d --time-limit 900`, once with and once without `--no-fallback`. All 16 runs
    finished, the longest well inside the limit. (Run times were not recorded: the timing in the
    trial loop was broken; the full run will record them.)
  - Dutchman: `dutchman convert <f3d> -o dNN.sc --verify-timeout 900 --json`. Its reports say
    `solidcraft.found 0.59.0, known_newest 0.55, target 0.52`. Quirk: it named every output
    `dNN (2).sc` although no `dNN.sc` existed.
  - Measured with `mitcad-cli info --json` and `solidcraft-cli eval` against Fusion's manifest
    (volume, area, solid body count, 1e-3 relative): `~/cad/mitcad-compare/compare_trial.py`.

  | # | steps | MitCAD: parametric / fallback / skipped | shape | history only: parametric / skipped | shape | Dutchman: rebuilt of total, mode | shape |
  |---|---|---|---|---|---|---|---|
  | 1 | 11 | 11 / 0 / 0 | matches | 11 / 0 | matches | 5 of 11, partial history | matches |
  | 2 | 4 | 4 / 0 / 0 | matches | 3 / 1 | matches | 0 of 4, import | matches |
  | 3 | 38 | 32 / 0 / 6 | matches | 32 / 6 | matches | 13 of 38, import | differs |
  | 4 | 13 | 13 / 0 / 0 | matches | 13 / 0 | matches | 5 of 13, partial history | matches |
  | 5 | 43 | 40 / 3 / 0 | matches | 40 / 3 | matches | 10 of 42, partial history | matches |
  | 6 | 36 | 22 / 6 / 9 | differs | 21 / 16 | differs | 0 of 30, import | differs |
  | 7 | 11 | 10 / 1 / 0 | differs | 10 / 1 | differs | 1 of 11, import | differs |
  | 8 | 36 | 31 / 1 / 4 | matches | 29 / 7 | differs | 19 of 35, partial history | differs |

  Reasons Dutchman gave for stopping, one per design: primitives without a placement (box,
  cylinder), a base feature changed later by a split, a mesh base feature, a fillet with a tangency
  weight, a sketch that is not an earlier mapped sketch, a face reference cadmpeg does not resolve;
  design 6: no part's history written at all.
- **Caution on reading the table:** 8 designs say nothing yet about the hub as a whole. MitCAD's
  "skipped" items may be items without geometry (to be checked in its report before counting them
  against it). Step counts differ slightly between the tools (each counts timeline items its own way).
- **Not done yet:** the toolkit's column. Its `.sc` files are referenced by bare name in
  `rebuild-report.json` (fixed in the script); measuring them on 0.59.0 waits until the "solidcraft"
  session's golden run is finished, so the two runs don't share the CPU.
- **Coordination:** messaged the "solidcraft" session, which is verifying 0.59.0 fixes against the
  golden set and the frozen-step count, to share machine time and reuse its 0.59.0 translation.
- **Decided** (owner): the "solidcraft" session reruns this toolkit on all 215 designs with 0.59.0,
  after reporting its two current test designs. Output: `~/cad/fusion-rebuild-0.59` (same layout as
  `~/cad/fusion-rebuild`: `<outdir>/<path>/<sc_file>`). The 0.41.0 run stays as the "before" column.
  The golden suite passed on 0.59.0 (6/6, reported by that session). Candidate SolidCraft fixes for
  frozen steps are not to be cited until that session has verified them.
- **Toolkit column of the trial** (this toolkit's existing `.sc` files, built on 0.41.0, measured on
  0.59.0 with `solidcraft-cli eval --allow-errors`):

  | # | toolkit on 0.41.0 | on 0.59.0 |
  |---|---|---|
  | 1 | exact (11/11) | matches |
  | 2 | exact (4/4) | differs: Sketch1 fails, "attached face's component ownership changed; reattach explicitly"; volume −37.6 % |
  | 3 | exact-with-frozen-steps (22 + 16 frozen) | differs: an extra mesh body of Fusion's whole size beside the rebuilt bodies; +56 % |
  | 4 | exact-with-frozen-steps (12 + 1) | differs: 2 bodies instead of 1, volumes add up exactly, area +19 % (not joined) |
  | 5 | partial-but-matching (34 + 8) | matches |
  | 6 | imported-as-is | differs |
  | 7 | volume-mismatch | differs |
  | 8 | volume-mismatch | differs |

  Explained by the "solidcraft" session (it evaluated the same files on 0.41.0 and 0.59.0):
  - **Design 2: a real 0.59 change** when opening an older file: exact on 0.41.0, Sketch1 fails on
    0.59.0. A fresh translation on 0.59.0 is exact again (4/4). Affects only files carried over.
  - **Design 3: not a 0.59 change** (identical on both). The extra body is the scan mesh the design
    starts from (`measured_by: mesh`). Our measurement now leaves mesh bodies out, like the
    translator's verify; Dutchman's design 3 then matches. The toolkit's design 3 still does not
    (solids 20,134 mm³ vs Fusion 35,657 mm³; the mesh alone is 35,630 mm³), so Fusion seems to count
    the converted scan as a solid. **Unresolved**, question open with that session.
  - **Design 4: not a 0.59 change, a weakness of this toolkit's grading.** Identical on both
    versions; the translator's own verify also reports 2 bodies where Fusion has 1 (volume equal,
    area +19 %), yet it graded the design exact-with-frozen-steps. The grade checks volume but
    missed the body count. Flagged to the owner by that session. **Belongs in the video**: it is
    our own tool's error.
- **Design 3 resolved, and a toolkit bug found** (by the "solidcraft" session): the toolkit's
  verify measures the command script `<stem>.json`, not the `.sc`. For design 3 the script gives
  Fusion's volume exactly; the `.sc` is an older file (Dec 1 vs Dec 4). On Dec 4 `run --save` failed
  (features referring to bodies the translator removes before importing a frozen state), and the
  translator kept the old `.sc` silently and still named it in the report. In the 0.41.0 run,
  **27 of 215 designs have a `.sc` more than an hour older than their coverage file** (20
  exact-with-frozen-steps, 4 partial-but-matching, 3 volume-mismatch). So for those designs **the
  file a user opens is not the graded result**. Reported to the owner by that session. **Belongs in
  the video.**
- **Toolkit column, two measures from now on:** "as graded" (the script, as the toolkit's verify
  does) and "as delivered" (the `.sc` a user opens). Trial on 0.59.0:

  | # | grade on 0.41.0 | as graded (script) | as delivered (.sc) | .sc older than script |
  |---|---|---|---|---|
  | 1 | exact | matches | matches | no |
  | 2 | exact | volume exact, 2 bodies instead of 1 | differs (0.59 change, Sketch1 fails) | no |
  | 3 | exact-with-frozen-steps | matches | differs (stale file) | yes |
  | 4 | exact-with-frozen-steps | 2 bodies instead of 1 | same | no |
  | 5 | partial-but-matching | fails on 0.59.0 at step 93 ("the selected planar face no longer exists") | matches | no |
  | 6–8 | imported-as-is / volume-mismatch | differs | differs | no |

  Old scripts and old `.sc` files both drift on 0.59.0, so this column is **provisional**; the real
  one comes from the fresh 0.59.0 translation. Designs 2 and 4 show the same grading gap: volume
  checked, body count not.
- **Measurement rule changed:** mesh bodies (`measured_by: mesh`) are left out of the SolidCraft
  totals, because Fusion's manifest counts solids only. Applies to Dutchman and the toolkit alike.
  Re-measured trial: Dutchman design 3 now matches; the rest unchanged.
- **From the "solidcraft" session** (its findings, not re-checked here): on Windows the translator's
  fast lockstep session never works (`select.select()` on a pipe raises WinError 10093), so every
  step rebuilds from scratch: translator timings on this machine are not representative. SolidCraft
  0.59.0 imported one 2,391-body STEP about 6× slower than 0.41.0 (106 s vs 17 s). Its test runs on
  two large designs stalled without results.
- **Browser access for the community research:** the Reddit API is no longer self-service (Reddit's
  Responsible Builder Policy, Nov 2025; approval needed, reported 2–4 weeks). Decided to read
  Reddit, X and the blocked forums through Claude in Chrome instead; not connected yet.

## 2026-12-10: quote checks and CAD ACID

- Hackaday (39 comments), Bambu forum (thread 261366, read via its JSON) and ModelRift checked word
  for word; all quoted phrases found. Names, dates and full sentences added to 05. The Bambu thread
  never mentions MitCAD. ModelRift has no byline and discloses it builds an AI CAD tool.
- CAD ACID tests read: SolidCraft 0.59.0 60/72 (tied with Fusion), MitCAD 0.81.0 55/72, SOLIDWORKS
  2027 53/72, FreeCAD 26.3 46/72. Benchmark is close to SolidCraft (links its issues and a Dutchman
  corpus); author not named. Added to 05 with caveats.

## 2026-12-10: toolkit fixes (from the "solidcraft" session)

- Lockstep session mode now works on Windows (before, it silently fell back to the slow path), so
  translator timings taken before this fix on Windows are not representative.
- A stale `.sc` from an earlier run is never kept any more; the report gains `sc_partial` and
  `sc_save_error`.
- Root cause of design 3's broken `.sc`: frozen steps rename replaced bodies to "replaced at step
  N #k", SolidCraft rewrites that name into earlier features, so a from-scratch replay fails.
- That session is now running designs 101/102 (2,391-body assembly) on 0.59, `--jobs 2`; no timings
  are taken here meanwhile. Full 215 rerun follows later.
- Windows: killing `solidcraft-cli.exe` on a timeout leaves its `solidcraft.exe` child (5–8 GB)
  running. `compare_trial.py` now ends the whole process tree (`taskkill /T /F`); the full-run
  harness must do the same, for MitCAD and Dutchman calls too.

## 2026-12-10: designs 101/102 on 0.59.0 (from the "solidcraft" session, fresh translation, Windows fixes)

(v1 = design 101, v2 = design 102: two versions of the same large assembly. Body names are
replaced by letters.)

| | translated | frozen | volume vs Fusion | grade | `.sc` |
|---|---|---|---|---|---|
| v1, 0.41.0 | 90/195 | 80 | −0.145 % | exact-with-frozen-steps | not flagged, but partial |
| v1, 0.59.0 | 97/195 | 73 | −0.004 % | exact-with-frozen-steps | partial (`sc_partial`) |
| v2, 0.41.0 | 94/203 | 83 | −0.13 % | exact-with-frozen-steps | not flagged, but partial |
| v2, 0.59.0 | 101/203 | 76 | −0.005 % | exact-with-frozen-steps | partial (`sc_partial`) |

- 0.59.0 translates 7 more steps in each version and freezes 7 fewer; the volume error falls
  about 30-fold.
- The `.sc` a user opens is partial in both versions: the full replay fails on 15 of 18 features
  because of the "replaced at step N" rename. In the 0.41.0 run this was already the case but not
  reported. So for designs 101/102: "as graded" = the script, "as delivered" = a partial `.sc`.
- **Counting "translated":** the report's `steps_translated` (122 v1 / 127 v2; 0.41.0: 115 / 120)
  = status "translated" (97 / 101; 0.41.0: 90 / 94) + "carried" (25 / 26). Carried steps are
  construction geometry (v1: 20 construction points, 5 construction planes) with no SolidCraft
  command of their own: the features using them carry the geometry, so the shape is the same, but
  the named plane or point is not there to edit. Frozen = the rest (195 − 122 = 73).
  **Rule for 04-results:** show both: "became a SolidCraft feature" (97/101) and "effect kept in the
  rebuild with history" (122/127, the toolkit's own 63 %), with a footnote. MitCAD's "parametric"
  count is compared with the first; check how MitCAD counts construction planes before comparing.
- Started 2026-12-10: MitCAD (±fallback, `--time-limit 3600`) and Dutchman (`--verify-timeout
  3600`) on designs 101 and 102, one at a time, timed (a local script, outputs in
  `~/cad/mitcad-compare/` (local)). The "solidcraft" session waits for "done" before its 215 rerun.

## 2026-12-10: designs 101/102, three routes (machine otherwise idle)

**Measurement rule for designs with hidden bodies.** Fusion's manifest totals cover visible
solids only (v1: 5 of 2,427 bodies; v2: 1 of 2,428), while every route also keeps hidden bodies, so
totals cannot be compared (all routes "differ" on totals). Instead: each visible solid from the
extracted Fusion timeline (last step) must have a route body with volume and area within 1e-3,
matched by geometry, each route body used once (`match_visible.py`).

| | MitCAD | MitCAD history only | Dutchman 0.5.1 | toolkit, as graded (script) | toolkit, as delivered (.sc) |
|---|---|---|---|---|---|
| v1 visible solids reproduced | 5 of 5 | 5 of 5 | 5 of 5 | **2 of 5** | **2 of 5** |
| v2 visible solids reproduced | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 | 1 of 1 |
| v1 history | 177 parametric, 2 partial, 12 fallback, 6 skipped of 197 | 173 / 3 / 0 / 21 | 30 of 199 features rebuilt (`partial_history`) | 97 features + 25 carried, 73 frozen of 195 | `.sc` partial: 15 features fail |
| v2 history | 185 / 2 / 12 / 6 of 205 | 181 / 3 / 0 / 21 | 32 of 208 | 101 + 26 carried, 76 frozen of 203 | 18 features fail |
| run time v1 / v2 | 370 s / 364 s | 365 s / 361 s | 83 s / 90 s | (from the "solidcraft" session) | |

- **MitCAD:** replay deviates from the file first at timeline item 31; with fallback, items 31, 32,
  97, 99, 113, 131–134, 137, 138, 141 come in as stored bodies ("replay replaced by stored bodies").
  The 6 skipped items of the normal run carry no geometry (groups, component inserts, occurrences).
  Without fallback, 21 skipped = those 6 + 3 base features + the 12 that fell back (offset faces
  10.3 % off, chamfers/fillets "wider than face", combines whose bodies do not intersect).
  The visible solids still match without fallback: the differing bodies are hidden ones.
- **Dutchman:** history stops at "Combine1" ("selects a body that an earlier feature has not
  named"); the rest is the imported final shape.
- **Toolkit, a new finding about our own tool:** its total is −0.004 % off Fusion, but per body
  three of design 101's five visible solids are off by more than 1e-3: body A +0.17 % volume,
  body B −0.12 % / −0.13 %, body C −0.09 % volume / +0.19 % area. The errors cancel
  in the total. Grading by total volume hides per-body deviations. Body D and Body1 match.
- **Caveat on fairness:** MitCAD and Dutchman match because they fall back to the file's stored
  bodies where their replay fails; the toolkit's frozen steps import Fusion's STEP state instead.
  "Matches Fusion" is therefore a statement about the shape, not about editable history; the
  history rows above are the second half of the comparison.
- **Toolkit run time** (from the "solidcraft" session, 0.59.0, one job: translation + lockstep +
  final verify + `.sc` save): v1 94 min (script done after 78 min), v2 107 min (script after 91 min).
  Not comparable one-to-one with MitCAD's 6 min: it includes lockstep checking after each step.
- **Why the toolkit graded design 101 exact anyway:** `match_bodies` pairs bodies with volume
  within 0.2 % (0.5 % with equal face count or for a body imported from a Fusion STEP state), on
  the assumption that the two kernels measure the same body 0.2–0.4 % apart.
- **Checked here: that assumption does not hold for this design.** SolidCraft 0.59.0 measures
  Fusion's own STEP export of design 101 (5 visible solids, 2 s) against Fusion's numbers: body A and
  body B 0.0000 %, body D 0.0005 % / 0.0046 %, Body1 0.0025 %, body C −0.018 % /
  +0.006 %. So the toolkit's +0.17 %, −0.12 % and −0.09 % / +0.19 % are **real geometry
  differences**, and the 0.2–0.5 % pairing tolerance is too loose to catch them. For the video: our
  tool's "exact" was too generous here.

## 2026-12-11: full 215 rerun on 0.59.0 started (by the "solidcraft" session)

- One job, CPU-heavy, many hours; designs 101/102 are redone in it. Outputs replace
  `~/cad/fusion-rebuild-0.59` (`rebuild-report.json` rewritten at the end). No timed runs here
  until it reports done. The STEP-measurement finding was confirmed by that session and passed on
  to the toolkit's owner with the other grading gaps.
- 2026-12-11 12:09: Windows Update rebooted the machine after 112 of 215 designs (designs 101/102
  included). The session resumes the remaining 103 into the same folder; `rebuild-report.json` is
  rebuilt for all 215 at the end. Timings of designs that span the reboot are not usable.

## 2026-12-12: toolkit 0.59 rerun complete; three-way run over all 215 started

- From the "solidcraft" session (finished 2026-12-11 18:15), toolkit grades 0.41.0 → 0.59.0:
  exact 30 → 33, exact-with-frozen-steps 95 → 95, imported-as-is 50 → 53, partial-but-matching
  12 → 17, volume-mismatch 26 → 17. Two designs got worse: 51 (`solid.offset_face` fails on 0.59)
  and 203 (lockstep passes, final replay gives 7 bodies, 56 % off). On 0.59 the verify count
  includes hidden bodies, so 8 designs graded by the hidden-bodies rule no longer match Fusion's
  visible-only total (3 by ≥ 5 %). Numbering of 51/203 to be confirmed against ours.
- `run_all.py` (in `~/cad/mitcad-compare`, outputs in `all/`): designs numbered by their order in
  `fusion-export/manifest.json`. Per design, one process at a time: MitCAD (`--time-limit 900`),
  MitCAD `--no-fallback`, Dutchman (`--verify-timeout 900`), each timed, 1 h hard stop with the
  process tree ended; then the toolkit's 0.59 script ("as graded") and `.sc` ("as delivered") are
  measured. Verdict: every visible Fusion solid matched per body (1e-3); for designs without
  hidden bodies also the totals (solid count, volume, area). Bodies SolidCraft cannot measure are
  counted separately (`unmeasured_bodies`).
- Test on design 1 (a scan turned into a solid, one base feature): MitCAD matches with fallback; without
  fallback it has nothing (the base feature is skipped); Dutchman writes the body but SolidCraft
  cannot measure it ("nonpositive mass or volume"), so it counts as differs; toolkit matches.
- **Numbering, decided:** `04-results` uses one number per design: its 1-based position in the
  sorted list of stems (the "solidcraft" session's numbering, `my_number` in
  `~/cad/fusion-rebuild-0.59/grades-0.59.json`). `run_all.py`'s file names (`dNNN`) follow the
  manifest order and are mapped by stem when the table is written. Their design 51 = our run's 53,
  203 = 209; both went from exact-with-frozen-steps to
  volume-mismatch. The trial's 1–8 are labels for the trial only.
- Grades for all 215 (0.41 and 0.59, regraded from the coverage files, equal to the run reports
  where those exist) are in `grades-0.59.json`.
- **Caveat on the toolkit's 0.59 grades** (from the "solidcraft" session, 2026-12-12): the 0.59
  rerun used **older translator code** than the 0.41 run. Its branch started from a local main 33
  commits behind origin/main, without among others the marker roll-back fix (9c30ccf) and the
  frozen-state fix (38996b5). So 0.41 → 0.59 grade differences are partly code, not SolidCraft:
  design 203 and design 19's 740× volume come from the missing marker fix. Design 51 is a real
  0.59 issue: `offset_face` on the mesh-converted body fails ("an edge tolerance over 1 mm" in
  SMLib). **Do not present 0.41 vs 0.59 grade counts as a SolidCraft improvement** until the rerun
  is repeated with current toolkit code.
- That session ran light SolidCraft checks 2026-12-12 21:49:50–21:51:50 WEST (corrected), one process at a time;
  designs timed in that window get a note in 04-results.

## 2026-12-13: 215 run finished; measurement corrected before any result is used

- `run_all.py` finished (MitCAD 3.2 h, MitCAD without fallback 2.8 h, Dutchman 1.9 h of run time;
  no timeouts; Dutchman exited non-zero on 5 designs, 4 of them with no output file).
- First-pass counts (**not to be used**): MitCAD 180, history only 113, Dutchman 160, toolkit 175 /
  174 of 215 "match". 20 designs "differ" on every route, which pointed at the measurement:
  - **The timeline reference is incomplete:** `bodies_after` covers the root component only
    (design 31: 1 body there, Fusion 4 solids), and designs without a timeline have none.
  - **MitCAD was under-counted in assemblies:** `info` lists bodies once per component; the placed
    copies are its `instances` (design 68: 419 bodies, 1,151 instances, Fusion 1,154 solids). The
    instances carry volume, area and `visible`.
  - Designs 43, 48, 60: all three routes agree with each other and are 0.2–0.28 % off Fusion's
    manifest; to be checked against the STEP reference (Fusion's own figure may be the outlier).
- **New reference** (`rejudge.py`): Fusion's own STEP export (visible bodies of the final state, every
  occurrence), measured per body by SolidCraft; trusted only when its body count equals the
  manifest's solid count and its totals are within 1e-3 of the manifest. Routes are matched body
  by body against it; MitCAD by its solid instances, with its visibility flag for extra bodies.
  Body lists are cached in `all/bodies/`.
- Fixed `rejudge.py`: a plain MitCAD design has no `instances` list (first fix read 0 bodies there).
  Remaining unclear references sorted into classes (`final.py`): per body vs STEP 184 + 4 (STEP right
  count, Fusion's own figure 0.2–0.65 % off and the OCCT kernel agreeing with STEP), totals 15, not
  judged 12 (9 with no solid in Fusion, 3 with hidden bodies and no usable STEP).
- **Results written to `04-results.md`.** Of 203 judged: MitCAD 192, MitCAD history only 114,
  Dutchman 165, toolkit 171 (as graded and as delivered). History alone reproduces Fusion in 114
  (MitCAD) vs 29 (toolkit, no frozen step) vs 9 (Dutchman, full history). Next check before saying
  "editable": a parameter-change test (`--set` / `--param`).

### 2026-12-13: parameter-change test, first half (no Fusion referee yet)

- **Set-up** (`~/cad/mitcad-compare/param_test.py`). 10 of the 215 designs have user parameters
  (57, 66, 133, 162, 203–208). Each of 20 changes, one parameter at a time, was applied to every
  route: MitCAD `import-f3d --set` (normal and `--no-fallback`), SolidCraft `eval --param` on
  the toolkit script, its `.sc`, and the Dutchman `.sc`. For each route we recorded whether the
  bodies differ from its unchanged result and which features fail. The run went one process at a
  time, during soldcraft's rerun.
- **MitCAD** follows the change in 14 of 20 (normal import) and 16 of 20 (history only). Without
  any change no features fail, except 12 in design 203 (already there). After a change, new
  failing features appear in 8 cases (designs 66, 203, 204, 205, 206, 208: 1 to 13 features).
  Whether Fusion fails there too is still open.
- **Toolkit:** its bodies stay the same in 19 of 20 and the 20th fails (207, thickness). The
  script declares the user parameters (`parameters.add`), but its features carry plain numbers:
  across the 10 designs, at most one parameter per design is referenced by a feature. The one
  that is (207) moves the plate, but the hole keeps a fixed pick point that no longer lies on a
  face, so the rebuild stops. Frozen steps are STEP inserts and cannot follow anyway.
- **Dutchman:** 5 of 20 cases fail because the parameter is not in its file (designs 66 and 162),
  and 2 refuse the change ("would flip the sketch over", 204 and 205). It follows the change in 1
  (206, with 2 failed features). The other 12 stay the same.
- **Referee pending:** `fusion_param_probe/` (a script run inside Fusion) imports each `.f3d` as a
  new unsaved document, exports STEP unchanged and after each change, and closes the document
  without saving. Then `param_test.py --judge` compares every route with Fusion per body.

### 2026-12-14: PhysCAD (desk research)

- Viewers named PhysCAD in the comments. A research agent read physcad.io, its release notes,
  Hacker News and two forums; written up in `07-physcad.md`. In short: closed source, $49.99
  once, one developer, v0.9.0 on 2026-11-05 to v0.9.38 on 2026-12-14, Windows/macOS/Linux, Open
  CASCADE. It opens .f3d files as a Labs feature since v0.9.18 (2026-11-22), with part of the
  history. There is no documented CLI for import, parameters and measuring, only a headless MCP
  server on a licensed machine. No sign of shared code or people with SolidCraft or MitCAD.
- Not tested: that would take buying a licence and a harness that drives its MCP server. The user
  decides.

### 2026-12-14: parameter-change test, judged against Fusion

- The user ran `fusion_param_probe` in Fusion. It exported 7 of the 10 designs. Fusion refuses
  57, 133 and 162 from a local .f3d ("New design cannot be created from a local file containing
  external references"), so 5 of the 20 changes have no referee. For all 7 designs, Fusion's
  unchanged re-import matches the original STEP reference body for body.
- `param_test.py --judge`, of 15 refereed changes, gives Fusion's changed part: MitCAD 3 (normal)
  and 5 (history only), toolkit 0, Dutchman 0. MitCAD follows 8 more changes but gets them wrong
  (1.5 to 80 % in volume, mostly with 4 to 16 failed features). The normal import keeps the
  stored bodies of a fallback step in 208, so that part does not change; history only matches
  there. Fusion itself fails a chamfer after 3 of the changes (204, 206).
- Written to `04-results.md`, section "Does the history follow a parameter change?". Outline
  chapter 8 updated.
- Open: referee the 5 changes in 57, 133 and 162 by opening them from the hub instead of the local
  file (read only, nothing saved), if the user agrees. Sketch-dimension changes not tested.

### 2026-12-14: parameter test, the 3 designs from the hub

- With the user's go, `fusion_param_probe_hub` opened 57, 133 and 162 from the hub by file ID
  (versions 12, 1 and 2, the same as the backup), applied each change in memory, exported STEP and
  closed without saving. Their unchanged exports match the original references.
- Judge fix: `--judge` had passed 0 hidden bodies for every design. 57 (17 hidden) and 162 (116)
  need the real count, as `rejudge.py` uses it. Only 57's verdicts changed; the earlier 15 cases
  all have 0 hidden bodies. The earlier verdicts are kept in `param/judged-hidden0.json`.
- 57: both changes leave Fusion's part unchanged, so they are not counted. Final, of 18 changes:
  MitCAD 4 (normal) / 5 (history only) right, 10 / 11 follow but wrong, 4 / 2 unchanged; toolkit
  0 right (17 unchanged, 1 error; `.sc` 18 unchanged); Dutchman 0 right (1 wrong, 10 unchanged,
  7 no result). 133: only MitCAD's normal import is right. 162: everyone is wrong or unchanged.
  `04-results.md` and the outline are updated.
- Range of MitCAD's wrong results (history only), with 133 and 162: 0.6 to 80 % in volume;
  162 and 133 have no failed features.

### 2026-12-14: decisions and the demo plan

- PhysCAD: no licence (user's decision); it stays in the outlook.
- Roles: this session documents, prepares and records demos. The `crosslink-channel` session does
  the final video plan, the edit, the overlays and the comment screenshots.
- Demo takes picked for a visible parameter change (`09-demo-plan.md`): A 203 (MitCAD right),
  B 207 (MitCAD right), C 208 (fallback trap: normal import stays, history only right), D 66 (MitCAD
  wrong, Fusion +80 %). Files in `~/cad/mitcad-compare/demo/` (local).

### 2026-12-14: why the toolkit's history does not follow a parameter change

Diagnosis from the translator's code and the 0.59 scripts (no toolkit change made):

1. **Sketch dimensions are off by default.** `emit_sketch_relations` runs only with `--constraints`
   ("an over-constrained one fails the whole script"). Fusion has 1,065 sketch dimensions in 91
   designs, and the scripts contain 0. Sketches are fixed coordinates, so a parameter that drives
   a sketch dimension (design 207: the plate size `dimX`/`dimY`) has nothing to drive.
2. **Frozen steps replace the body.** 180 of 215 scripts contain a STEP insert. From a frozen step
   on, the body is the one Fusion exported, so every change before it is lost. Design 207: the
   pattern (driven by `numX - 1`) is frozen. The most frozen kinds: extrude 436, occurrence 254,
   cylinder 194, offset faces 136, fillet 98, hole 80.
3. **Counts become lengths.** `parameters.add` passes `unit` only when it is not empty. SolidCraft
   then takes a bare number as mm, and `(numX * 25) * 1 mm` becomes an area that is refused: 138
   parameters in 6 designs (`parameters_refused`). Tested on 0.59.0: with `"unit": ""` it works.
4. **Pick points are absolute coordinates.** Hole positions and face picks are fixed points. When
   a parameter moves a face, the point misses it (207: the thickness breaks the hole).
5. **Nothing tests a change.** Grading and the lockstep compare with Fusion at the default values
   only.

### 2026-12-14: proof of concept, design 207 made parametric by hand

- A copy of the toolkit's script for design 207 (`~/cad/mitcad-compare/poc/d207-poc.json`; toolkit
  and `fusion-rebuild*` untouched), with four changes, each one of the diagnosed causes:
  1. `"unit": ""` for the counts (`numX`, `numY`), so `dimX`/`dimY` are lengths and are kept;
  2. the plate sketch with horizontal/vertical constraints and two dimensions `dimX`, `dimY`
     (dof 0);
  3. the hole position as expressions (`["25 mm", "25 mm", "thickness"]`) instead of a fixed
     point;
  4. the frozen pattern translated: `solid.pattern.rectangular` with `numX - 1` / `numY - 1` and
     Fusion's own directions. In Fusion, direction one is Y, driven by `numX`; a first try with X
     was off by 7.5 holes after the change, so the directions have to come from the timeline
     (`directionOne`/`directionTwo`, which the extractor already records).
- Judged against Fusion's exports (`run_poc.py`): unchanged, `numX` = 6 and thickness = 2 mm all
  **match** (volume and area within 1e-3), with no failed features. MitCAD also gets 207 right; the
  delivered toolkit 0 of 2.
- What it shows: for this design the data was all in the timeline already. The toolkit lost it
  in the translation (unit, sketch dimensions off, fixed point, pattern frozen). One design, done
  by hand; whether the translator can do it in general is not shown.

### 2026-12-14: wider parameter test, sketch dimensions in 40 designs

- `param2_select.py`, `param_test.py --dir param2`, and `fusion_param_probe2` (the user ran it; all
  40 designs from the local .f3d). Fusion's unchanged exports match the original references.
- Counted: 32 changes (6 leave Fusion's part unchanged; in 151 and 190 Fusion drops the body, an
  empty STEP with no error shown). 27 of them Fusion makes cleanly: MitCAD 8 right (normal and
  history only alike), 10 wrong, 9 unchanged; Dutchman 3 right (history mode, Fusion's names and
  values carried), 2 wrong, 19 unchanged, 3 errors; toolkit 0, because its scripts carry no
  sketch dimensions. In the 5 changes where Fusion's own features fail, no route is right.
- **Trap found:** the toolkit's delivered `.sc` accepts `--param d1`, but that `d1` is SolidCraft's
  own auto-name for a feature input. Its part changed by +42 % to +20,791 % where Fusion's changed
  by +8 to +20 %. A fix that brings in sketch dimensions has to give them Fusion's names, or the
  referee addresses the wrong parameter. Told soldcraft.
- Written to `04-results.md`, section "Wider test: sketch dimensions".

## 2026-12-15: toolkit rebuilt with current code, measured again

- The "solidcraft" session rebuilt all 215 designs on SolidCraft 0.59.0 with current translator
  code (origin/main ab6bd5a plus its Windows commits, which do not change results), `--verify`,
  one job; 116 designs were translated again. Its grades, 0.41 / first 0.59 / this rebuild: exact
  30 / 33 / 33, exact-with-frozen-steps 95 / 95 / 96, imported-as-is 50 / 53 / 53,
  partial-but-matching 12 / 17 / 17, volume-mismatch 26 / 17 / 16, no grade 2 / 0 / 0. Against 0.41
  only design 51 is worse (SMLib `offset_face`, as known); 203 is exact-with-frozen-steps again
  (the marker fix).
- Measured here with the same referee as the 215 run (`measure_main.py`: script and `.sc` of every
  design, per body against Fusion's STEP export, within 1e-3; body lists cached as
  `*-main.json`): **175 of 203 match** for both the script and the `.sc` (was 171). Better: 31,
  143, 203, 211; worse: none. History alone (grade exact and matching) still 29.
- Of the 4, only 203 changed grade; 31, 143 and 211 kept their grade but now match per body.
- A 13-design sample on SolidCraft 0.64 (soldcraft, `docs/windows-test-results.md` on
  `windows-test`) gives the same grades and drift as 0.59; design 48 has one `split_body` step
  refused, 51 fails there too. Not used in `04-results`.
- The parameter tests are not repeated for this rebuild: main has no parameter fix, so the
  toolkit stays at 0 there until soldcraft's parameter branch is measured.
- Privacy: two short descriptions close to design names (LOG 2026-12-12 numbering note; demo
  plan takes B and C) replaced by numbers or generic words.
- Written to `04-results.md` (table, per-grade table, lists, conclusions) and the outline's
  chapters 6 and 9.

### 2026-12-15: first state of the parameter fix, refereed

- soldcraft's branch `params-follow` (local, not pushed; outdir `fusion-rebuild-params-5`, the 50
  test designs only). It keeps empty units, turns sketch constraints and dimensions on, reserves
  Fusion's dimension names up front (the `d1` trap) and starts holes above their face.
- Refereed here with `param_test.py --reb … --tag params5` (new option: toolkit routes only, MitCAD
  and Dutchman results taken from the earlier run; same Fusion exports, same judge).
- User parameters, 15 clean changes (the 18 counted ones without the 3 where Fusion's own chamfer
  fails, as in `04-results`): **2 right** in the script and in the `.sc` (207 `numX`, 207
  thickness; was 0). Script: 1 wrong, 11 unchanged, 1 stops with an error (205: a sketch's face no
  longer exists after the change; 204 and 206 stop the same way in the Fusion-failing changes).
  `.sc`: 2 wrong (162, 203 thickness), 11 unchanged.
- Sketch dimensions, 27 clean changes: script **3 right** (34, 36, 95), 3 wrong, 14 unchanged, 7
  stop with an error (absolute edge or face picks that miss after the change, one over-constrained
  sketch, one profile lost). `.sc` **5 right** (25, 34, 36, 41, 95), 7 wrong, 15 unchanged. MitCAD
  gets 8 here; all 5 of the `.sc`'s are among them.
- Together 7 of 42 clean changes in the `.sc` (2 of 15 and 5 of 27), on the same 42 as MitCAD's 13
  (history only) and Dutchman's 3. (First written as "of 45", counting all 18 user-parameter
  changes; corrected the same day.) soldcraft's own count (2
  and 3) is the script route; the `.sc` follows two more because its picks stay on their features.
- Not in `04-results` yet: a branch in progress, not the toolkit as published.
