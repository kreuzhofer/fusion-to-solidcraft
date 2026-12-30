# Windows test: results

The plan in [`windows-test.md`](windows-test.md), followed section by section on 29 and 30 November
2026, on the same hub as the macOS run, then the full night loop over all 215 designs from 30 November
to 3 December. Designs are named A to J; the mapping stays with the owner.

## Machine

| What | Version |
|---|---|
| Windows | Windows 11 Pro 10.0.26300 (ANSI code page 1252, `LongPathsEnabled` = 0) |
| CPU, RAM | AMD Ryzen 9 5950X (16 cores), 64 GB |
| Fusion | 2706.1.17 |
| SolidCraft | `solidcraft-cli 0.41.0` (as on macOS), installed at `C:\Program Files\SolidCraft\solidcraft-cli.exe`; 0.59.0 (MSI) for the rerun in December, 0.64.0 (portable zip) for a sample |
| Python | 3.12.2 (`C:\Python312`) for every step and the loop; the `py` launcher also has 3.15.2, which the December rerun used |

## Summary

| Section | Result |
|---|---|
| 0. Set up | passed |
| 1. Without Fusion | passed |
| 2. Inventory | passed, counts identical to macOS |
| 3. Backup | passed after a fix (first run aborted on a hub listing error) |
| 4. Extract a sample | passed |
| 5. Convert | passed after a Windows fix (the step check fell back to `eval`: 85 min instead of 5) |
| 6. Night loop | passed after two Windows fixes (launcher, add-in manifest); one more encoding fix |

Five commits on this branch, each with what failed and why the fix is right:

| Commit | Windows only | What |
|---|---|---|
| ExportAllDesigns: retry hub listing calls with exponential backoff | no (made at the owner's request) | a transient `InternalValidationError` from `DataFiles.item` ended the backup |
| Translator: read the SolidCraft session without select() on Windows | yes | `select()` on a pipe: `WinError 10093` at every step check |
| Night loop: start Fusion with the launcher that has its .ini | yes | the loop started a `FusionLauncher.exe` that cannot start Fusion |
| CrosslinkNightRun: let Fusion for Windows load the add-in | yes | its manifest said `"supportedOS": "mac"` |
| Night loop: the translator and next_pass.py write their logs as UTF-8 | yes | a design name outside cp1252 would end the loop's translation |

## 0. Set up: passed

- Python 3.12.2 and SolidCraft 0.41.0 were already installed; nothing was installed for the test.
- `find_cli()` finds `solidcraft-cli.exe` without `SOLIDCRAFT_CLI`, also with `PATH` cut down to the
  Windows folders (it is found in `%ProgramFiles%\SolidCraft`).
- `py install.py --addin` names `%APPDATA%\Autodesk\Autodesk Fusion 360\API`; the three scripts appear
  under Scripts, CrosslinkNightRun under Add-Ins (but see section 6: Fusion did not load it).

## 1. Without Fusion: passed

`test_buckets.py`: built-in cases pass. `run_golden.py`: all 6 cases and the parametric rebuild check
pass, drift at most 1.4e-12, 3 s. No translator or SolidCraft difference between the platforms.

## 2. Inventory: passed

| | Windows | macOS |
|---|---|---|
| Fusion designs / other files | 215 / 5 | 215 / 5 |
| parametric / mesh-base / geometry-only | 137 / 15 / 63 | 137 / 15 / 63 |
| designs with real work | 154 | 154 |
| assemblies / big | 57 / 24 | 57 / 24 |
| could not open / listing errors | 0 / 0 | 0 |
| run time | 27 min 43 s | about 10 min |

Path length for all designs: longest 191 characters, 0 over 259.

## 3. Backup: passed after a fix

- **First attempt failed** while listing the hub, before anything was written:
  `RuntimeError: 2 : InternalValidationError : status.isOk() && files` from `folder.dataFiles.item(i)`
  in `collect()`. InventoryHub had listed the same hub shortly before without an error, so this is a
  transient failure of Fusion's cloud data service, not a path or encoding problem. `collect()` was the
  only hub walk without error handling. Fixed (owner's request): every listing call is retried with
  exponential backoff (7 tries, about 30 s); a call that keeps failing stops the run with the folder
  named, and nothing is skipped (a skipped design would be marked `gone_from_hub`).
- **First run:** `found 215 new 215 changed 0 moved 0 unchanged 0 failed 0 gone 0 (48m 15s)` (macOS:
  about 30 min). 215 `.step` and 215 `.f3d`, no temporary files left, no manifest record with an error;
  206 designs with a Fusion volume, 9 with 0 bodies.
- **Second run at once:** `found 215 new 0 changed 0 moved 0 unchanged 215 failed 0 gone 0 (0m 0s)`,
  no design opened.
- Longest path under `fusion-export`: 175 characters; no export failed on the path length.

## 4. Extract a sample: passed

Six designs: A and B parametric, C mesh-base, D geometry-only, E an assembly, F the design with the
most timeline steps (512; also a big assembly of 681 bodies). A's name has a non-ASCII character.

- **First run:** 4962 s (83 min), of which design F 3489 s. `summary.json`: `source` = `read from the
  inventory of 2026-11-29T11:20:32`, 6 found, none changed since the inventory. Schema 26 for all, no
  error on any step; D records `this is not a parametric design` (expected) and its final shape.
  Fusion's memory peaked at 26.9 GB.
- Non-ASCII file names are written correctly (checked on disk).
- Longest path under `fusion-timeline`: 149 characters.
- **Second run:** 1 s, all six skipped, no file written.

## 5. Convert: passed after a Windows fix

- **First run:** 84 min 49 s. Every design's `checks` held `session_error: OSError: [WinError 10093]
  Either the application has not called WSAStartup, or WSAStartup failed`. The translator's step
  check keeps one headless SolidCraft session open and waited for its answers with `select()` on the
  session's stdout pipe; Windows' `select()` accepts sockets only. Each check fell back to building
  the script from nothing with `solidcraft-cli eval`. Fixed: on Windows a thread reads the pipe into a
  queue; macOS keeps `select()`.
- **After the fix:** 4 min 52 s, same grades as the first run, no session errors. No `timeout`, no
  encoding error, no path error.
- **Incremental runs:** a second run with nothing changed took 0.2 s and marked all six
  `(unchanged)`; after touching one design's `.timeline.json` only that design was rebuilt (5.5 s).
  File times work on Windows.

| Design | Grade | Notes |
|---|---|---|
| A | (none) | built 0 bodies (a loft needs a state) |
| B | exact | 12/12 steps |
| C | volume-mismatch | +27.8 %, 3/9 steps |
| D | volume-mismatch | +12.4 % (see open problems) |
| E | volume-mismatch | the rebuilt volume is 740 times Fusion's |
| F | volume-mismatch | −22.2 %, 262/512 steps |

The translator asked for 183 states in 4 designs.

## 6. Night loop: passed after fixes

- `next_pass.py` before the loop: 137 new states in 4 designs (A 9, C 6, E 17, F 105).
- Fusion idle with one small design open: 4.0 GB private bytes (2.0 GB working set).
- **Launcher, first start:** "Error Launching Streamed Application: Configuration file
  `...\webdeploy\production\<version>\FusionLauncher.exe.ini` is missing or incomplete". There are
  two `FusionLauncher.exe` under `webdeploy\production`: one in the version folder without an `.ini`,
  one in the streamer folder with `FusionLauncher.exe.ini` (the Start menu target). Both had the same
  date; the loop took the wrong one. Fixed: only a launcher with its `.ini` counts. After the fix the
  loop found and started Fusion by itself; `FUSION_LAUNCHER` was not needed.
- **Add-in:** Fusion started, but the loop waited in vain for `_nightrun_alive.txt`: the add-in's
  manifest said `"supportedOS": "mac"`, so Fusion for Windows did not load it. Fixed
  (`windows|mac`). After that the add-in took each request within seconds.
- **Process:** found as `Fusion360.exe`; `FUSION_PROCESS` was not needed.
- **Quitting:** `taskkill` without `/F` closed Fusion within 30 s every time, no question on screen,
  never forced.
- **First loop, `--mem-cap 16 --jobs 2`:**
  - pass 1: 3 rounds, 2 restarts (`mem_stop` 18.8 and 16.4 GB; Fusion at most about 21 GB),
    `finished: nothing left to extract`, then the loop translated (6 min) and ran `next_pass.py` by
    itself; designs unchanged since the last translation were marked `(unchanged)`. `next_pass.py`:
    71 new states in design F.
  - pass 2: design F reached 22.1 GB after 10 min and 29.1 GB after 20 min without writing a state;
    `over the hard cap of 28.0 GB: ending Fusion from outside`, twice, then `two rounds without
    progress. Stopping`. (See open problems: the cap was too low for this design.)
- **Second loop, `--mem-cap 30 --jobs 2`:** 1 round of 84 min (two visits of design F, at most
  24.8 GB), `finished: nothing left to extract`, translation 8 min, `next_pass.py`: all 150 states
  asked for already on disk, `done: the translator needs nothing more from Fusion`.
- **Without an inventory:** with `inventory.json` and `_state_wanted.json` moved aside, the loop
  printed `no inventory (...) and no wanted list: run InventoryHub first`, exited 1 and did not start
  Fusion. With only `inventory.json` moved aside (as the plan says) it does not refuse; see open
  problems.

Grades, first conversion against the loop's last translation:

| Design | First conversion | After the loop |
|---|---|---|
| A | (none), 0 bodies | exact-with-frozen-steps (6 frozen) |
| B | exact | exact |
| C | volume-mismatch, +27.8 % | volume-mismatch, +45.1 % |
| D | volume-mismatch, +12.4 % | volume-mismatch, +12.4 % |
| E | volume-mismatch | exact-with-frozen-steps (8 frozen) |
| F | volume-mismatch, −22.2 % | volume-mismatch, −16.8 %, 263/512 steps, 36 frozen |

3 of 6 match Fusion after the loop (1 before).

## Comparison with the macOS run

Compared design by design with the macOS run of the same translator (main f4f6895, `--all --verify
--jobs 4`). All six sampled designs have the same grade, the same steps total / translated / frozen
(one exception below) and the same volume drift to 3 or 4 significant digits.

The exception is design F: 263 steps translated on Windows, 262 on macOS. Exactly 7 offset-faces
steps differ. On macOS they are untranslated ("no face geometry captured"); on Windows 6 of them fail
in SolidCraft and 1 diverges, so the grade and the drift do not change. The cause is
`INPUT_BUDGET_S` in ExtractTimeline: the faces a step works on are read before the step only during
the first 30 minutes of a design visit. The Windows machine got further in that time than the Mac.
The extraction therefore depends on the machine's speed (see open problem 9).

## Full run: all 215 designs

`nightloop.py --mem-cap 30 --jobs 4` over the whole hub, on main at 9c30ccf (with the fix for designs
saved with a rolled-back marker), from 30 November 18:39 to 3 December. The run was paused once for
other work on the machine and restarted twice:
- once after Claude Code stopped the loop for low memory;
- once to run the loop in its own terminal, outside Claude Code.

| Pass | What Fusion read | Took |
|---|---|---|
| 1 | all 215 designs | about 7 h of extraction (in two sessions), translation 1 h 54 min |
| 2 | 3,447 states in 119 designs | about 27 h, mostly the big assemblies (30 to 230 states per Fusion restart); translation 4 h 54 min |
| 3 | 341 states in 7 designs | 5 h 39 min; translation 3 h 24 min |
| 4 | 128 states in 1 design | stopped after two rounds without progress (see design H) |

It ended with "two rounds without progress", not "done". Every design except H has everything the
translator asked for.

### Grades against macOS

The macOS reference is main f4f6895, before the rolled-back-marker fix. Matched on the stem without
the hub prefix, NFC-normalised.

| Grade | macOS | Windows |
|---|---|---|
| exact | 30 | 30 |
| exact with frozen steps | 96 | 95 |
| imported as is | 50 | 50 |
| partial but matching | 12 | 12 |
| volume mismatch | 25 | 26 |
| no grade | 2 | 2 |

After the full rebuild with PR #6 (below), 212 of 215 designs have the same grade, and no design
exists on one side only. The four that differed in the night run:

| Design | macOS | Windows | Cause |
|---|---|---|---|
| G | volume mismatch (0.566) | exact with frozen steps (7.2e-07) | The rolled-back-marker fix, which the macOS reference predates. Expected. |
| H | exact with frozen steps, 491/289/202 (0.0184) | volume mismatch, 491/289/145 (0.0368) | Missing states (see below). |
| I | exact with frozen steps, 11/9/2 | volume mismatch, 11/7/3 (0.0091) | `solidcraft-cli` 0.41.0 crashes at one fillet with "thread 'main' has overflowed its stack", every time. |
| J | exact with frozen steps, 139/83/56 (0.0022) | volume mismatch, 139/107/0 (0.242); now exact with frozen steps, 139/83/56 (0.0022) | Fusion's Windows STEP export of one linked body is not a closed solid; SolidCraft drops it. Matches with the macOS state file (see below). |

Five more designs have the same grade but one step counted as translated on one side and frozen on
the other, with the same or nearly the same drift.

- **H** has 47 states that Fusion cannot reach on this machine. Opening the design and rolling the
  timeline back to them takes Fusion past 33.6 GB with `--mem-cap 30`, and past 37 GB with
  `--mem-cap 36`, before the first state is written; a cap of 36 already puts the hard cap at
  63 GB of 64. The run with 36 got 40 of the 87 missing states, and its drift went from 0.086 to
  0.0368. Environment, not code.
- **I:** the crash is in SolidCraft, not in this repository. It is likely the main thread's smaller
  stack on Windows (1 MB by default, against 8 MB on macOS).
- **J:** the extraction is complete: schema 27, nothing pending, 97 state files, 137 steps with a
  frozen state. Yet the translator freezes none of its steps; it translates 107 and diverges from
  step 3 on. The cause is the frozen state of step 1, a linked assembly with 2,400 bodies: SolidCraft
  imports 2,399 of them on Windows, so the lockstep pairing fails there and no later state is used.
  The missing body is a thin contact strip. In the STEP file Fusion wrote on Windows, its shell is
  not manifold: 68 edges are each used by four oriented edges instead of two (in a closed shell
  every edge is used exactly twice). The macOS file of the same body has 68 more edges and is
  closed, and the two files' data differ. Ruled out:
  - Fusion version: 2706.1.17 on both machines.
  - The linked document: one version only, unchanged since 2021.
  - Line endings: the file converted to LF gives the same result.
  - The translator: macOS translated J again on the current main and got its old result
    (56 frozen steps, all 2,400 bodies at step 1).

  So the difference comes from Fusion's STEP export on Windows. The translator now takes a frozen
  state whose only gap is bodies SolidCraft says it left out, and leaves those bodies out of later
  comparisons (`bodies_lost_on_import`). Translated again with that change, J gives 139/82/57 with
  all 120 lockstep checks passing and drift 0.0042 (the missing strip is about 0.002 of it). It is
  graded partial but matching, not exact: a rebuild short of a body is not the design as Fusion
  has it (`fidelity_capped`).

  With the macOS state file for step 1 in place of the Windows one, J comes out exactly as on
  macOS: 139/83/56, 121 of 121 lockstep checks, drift 0.0021806, exact with frozen steps. A
  re-extraction on Windows would write the broken export again; J would then fall back to
  partial but matching.

  A full rebuild of all 215 designs with PR #6 (`--full`, about 6 h 30 min with `--jobs 4`)
  changed J's grade and nothing else; no other design lost a body on import.

### Memory on Windows

Twice during the run, free memory fell to a few GB while Fusion itself used about 20 GB. The cause
was an `IPMClient.exe` left behind by a Fusion that the loop had ended. It kept running on its own and
grew to 22 GB in RAM (91 GB private), later 34 GB. The loop now ends it once no Fusion is running
(PR #3). In the last run it did so after both of its Fusion restarts.

## December: the conversion again on SolidCraft 0.59

Section 5 only, from 13 to 15 December. It ran over the 215 timelines and exports that the full run
above left, on main at ab6bd5a with the four fixes below, using `--all --verify --jobs 1
--verify-timeout 1800`. Fusion was not used. In this section designs are numbered by their sorted
path ("design 51"). The numbers are not the letters above, and the mapping stays with the owner.

### Grades

| Grade | 0.41 (the last full rebuild above) | 0.59 |
|---|---:|---:|
| exact | 30 | 33 |
| exact with frozen steps | 95 | 96 |
| imported as is | 50 | 53 |
| partial but matching | 12 | 17 |
| volume mismatch | 26 | 16 |
| no grade | 2 | 0 |

Steps summed over all designs: 3,533 → 3,600 of 5,913 translated, 1,603 → 1,595 frozen. No
timeout, no encoding error, no path error. 138 parameters in 6 designs were refused on both versions
(open problem 13).

Better on 0.59 (17 designs):

| Change | Designs |
|---|---:|
| volume mismatch → partial but matching | 5 |
| volume mismatch → exact with frozen steps | 4 |
| exact with frozen steps → exact | 3 |
| volume mismatch → imported as is | 2 |
| no grade → exact with frozen steps | 1 |
| no grade → imported as is (0.41: "STEP file has more than 20000000 parameters") | 1 |

Worse on 0.59: design 51 only, from exact with frozen steps to volume mismatch (8.2 % off). See open
problem 10.

### How the run went

- **Memory with two jobs.** The first attempt used two jobs, and the machine ran out of memory.
  On Windows, `solidcraft-cli.exe` does its work in a child `solidcraft.exe`, and ending the CLI
  left that child running (fix 1). One job from then on.
- **A session that grew while it worked.** In an earlier attempt, one lockstep session grew to
  38 GB on one design and was ended by hand. The memory limit (fix 3) acted only between builds, so
  it never saw it. Fix 4 also ends a session while it works. In the final run the largest session
  held 14.7 GB, and none was restarted or ended.
- **SolidCraft stopped answering.** On 14 December at 06:32, every call to SolidCraft started
  answering "no output" or "the SolidCraft session ended". This began 9 s after Windows logged a
  session unlock. The run carried on, so 116 designs ended without a grade. SolidCraft had not been
  updated, and small designs built again right after. Those 116 designs were built again; the 99
  graded ones were taken over unchanged, since nothing that sets a result had changed.
- **The system disk** logged "has a bad block" (disk event 7) every hour throughout. It is a
  Samsung 980 PRO 2 TB with firmware 3B2QGXA7, the version known to wear these drives out early. It
  was updated to 5B2QGXA7 on 14 December, and the events continue at about 3 an hour. No run failed
  on a read error. Environment, not code.

### SolidCraft 0.64.0 (a sample)

SolidCraft 0.64.0 came out on 14 December. It was tried from its portable zip through
`SOLIDCRAFT_CLI`. The CLI starts its own `solidcraft.exe`, not the installed one.

- `run_golden.py`: all golden cases pass.
- Design 51: the same refusal as on 0.59 (open problem 10).
- **13 designs built with the same translator:**
  - Which designs: 5 volume mismatches (design 51 among them), 3 partial ones with fillets, 3
    exact ones whose fillets are translated, and 2 with frozen steps plus fillets and chamfers.
  - All 13 have the same grade and the same volume drift as on 0.59, to the digits printed.
  - The three exact designs with fillets still match. 0.62 made "Keep Edges" the default for new
    fillets, and it changed none of them.
  - One step got worse. In design 48 (a volume mismatch on both versions), `solid.split_body` is
    now refused: "SMLib's check fails it as it was before this feature". The step after it then
    loses its body; 0.59 had used Fusion's state for that step.
  - Nothing got better.

  Switching to 0.64 would not change the result of this library.

### Fixes on this branch

| Commit | Windows only | What failed |
|---|---|---|
| 1. End the SolidCraft process the CLI starts, not only the CLI | yes | `Popen.kill()` on a timeout, and closing a session, ended `solidcraft-cli.exe` only. Its child `solidcraft.exe` kept running and holding memory. A timed-out `eval` child kept working after the translator had moved on, and an `mcp` child lived until its stdin closed. Every CLI call now goes through `cli_run`, and `kill_tree` ends the whole tree (`taskkill /T /F`). A 5 s timeout now returns in 5.3 s with no process left; before, 13 s with the child still running. |
| 2. Close the lockstep session before verify and the save | no; it saves memory everywhere | the session's model stayed in memory while verify and the save loaded the script again, so a big design was held twice |
| 3. Restart a lockstep session that holds too much memory | no; it acts only above the limit | one session reached 39 GB on one design. Over `--session-max-gb` (default RAM / (2 × (jobs + 1)), 16 GB here with one job), the session is restarted between builds. |
| 4. End a lockstep session that grows past twice the memory limit while it works | no; it acts only above the limit | fix 3 checks only between builds, and a session grew to 38 GB within one. A thread now ends a session that passes twice the limit, and the design falls back to building without the session. Tested with a 1 MB limit: the session was ended after 34 s, no process left. |

After each fix, `test_buckets.py` and `run_golden.py` pass.

## Open problems (described, not fixed: they concern macOS too)

1. **Memory cap and big assemblies.** One visit of design F needs more memory than `--mem-cap 16`'s
   hard cap of 28 GB; the extractor's own cap acts only after a visit, and the loop reads Fusion's
   memory every 10 minutes (22.1 GB, then 29.1 GB). Plan section 6 suggests idle memory + 3 GB as the
   cap; on a hub with big assemblies that makes the loop kill Fusion in the middle of a visit until it
   stops for lack of progress. The restart test needs a cap that small designs exceed, not one below
   what the biggest design needs for one visit.
2. **The no-inventory check in plan section 6.** `nightloop.py` refuses only when there is no
   inventory *and* no `_state_wanted.json`. After `next_pass.py` has written one, renaming
   `inventory.json` alone does not make it refuse: it started Fusion. The plan's step should move both
   aside (or the refusal condition should change).
3. **Two loops at once.** Nothing stops a second `nightloop.py` from starting while one runs (it
   happened once by accident during the test; it was stopped before it touched any file). Both
   would remove and write the same request files.
4. **Design D (geometry-only) imports 12.4 % too big.** Both STEP files of it, the backup's and the
   extractor's final state, import into SolidCraft at 1874.965 mm³ against Fusion's 1668.387 mm³
   (area 2249 against 2281 mm²). The two Fusion exports agree, so the difference is in how SolidCraft
   reads this body; it should show on macOS too.
5. **Design C gets worse with more states** (+27.8 % before the loop, +45.1 % after, 6 frozen steps
   instead of 3).
6. **Run times in Fusion are longer than on macOS:** inventory 27 min 43 s (about 10 min), first
   backup 48 min 15 s (about 30 min).
7. **Encoding outside the loop.** The loop now makes its child processes write UTF-8. Running the
   translator by hand with its output redirected to a file (`> log.txt`) on a Windows Python without
   UTF-8 mode would still fail on a design name outside cp1252 (none in this hub).
8. Cosmetic: paths in messages mix separators (`C:\Users\<user>/cad/fusion-inventory`,
   `C:\Users\<user>/cad/work\_nightloop-translate-1.log`); they work.
9. **The extraction depends on the machine's speed.** ExtractTimeline stops reading the inputs a
   step works on (the faces before the step) once a design visit has run for `INPUT_BUDGET_S`
   (30 min). Steps past that point have no input faces, and a faster machine gets further. Design F
   differs between the platforms for this reason, and 8 more of its steps lack their faces on both.
10. **Design 51: an offset that 0.41 built is refused on 0.59 and 0.64.** The design offsets three
    faces of an imported body by 0.45 mm in one step. SolidCraft refuses it with "SMLib's check
    refuses the result: not supported yet: an edge tolerance over 1 mm in SMLib". The middle face
    alone builds; either outer face alone is refused. Five later steps then lose their body, and
    the volume ends 8.2 % off. A two-command script (insert the STEP, offset the faces) shows it.
    This is a SolidCraft regression, not a translator one.
11. **Hidden bodies hide a volume difference.** Four designs are graded by the per-body check
    ("design has hidden bodies"), not by the total volume. In one of them the total is 8 % off
    Fusion's, and it still counts as matching. A body-by-body check of the final build would
    settle it.
12. **The grading lets small differences through:**
    - the number of bodies is not compared;
    - `match_bodies` allows 0.2 % per body, or 0.5 % when the face count is the same. On the
      largest design, three of five visible bodies are 0.09–0.17 % off while the total cancels
      out. SolidCraft importing Fusion's own STEP export is within 0.02 %, so a tolerance taken per
      design from that import would catch it.
13. **Parameters do not drive the rebuild.** Checked by a separate comparison on this machine,
    with Fusion as the reference, by changing a parameter in Fusion and in the rebuild: of 18
    changes the rebuilt scripts got 0 right, and of 27 sketch-dimension changes 0 too. Causes:
    - `translate()` passes `unit` only when it is not empty. SolidCraft then reads a unitless
      parameter as millimetres, and an expression that multiplies it by a length becomes an
      area. That is why 138 parameters in 6 designs are refused.
    - Sketch dimensions are written only with `--constraints`.
    - A frozen step replaces the body built before it.
    - Hole positions and face picks are fixed points, so they miss once a parameter moves the face.
    - Nothing in the grading changes a parameter.
14. **The `.sc` file is saved from a script that does not replay.** In 23 designs the full replay of
    the saved script fails (`sc_replay_errors`). The `.sc` is then saved with `--allow-errors`. The
    usual cause is the "replaced at step N" rename, which SolidCraft writes back into earlier
    features. Also, when the save fails and a `.sc` from an earlier run is still there, the
    `--allow-errors` save is skipped, and the old file stays and looks current.
15. **A SolidCraft session can stop answering for good** (see "How the run went": 116 designs
    without a grade after a Windows session unlock). The translator then grades each of the
    following designs as a failed build. It could stop after a run of such failures, or check one
    small known build before going on.
