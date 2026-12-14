# Background: F3D import in SolidCraft and MitCAD

Checked 2026-12-09 against GitHub. SolidCraft repository:
[tangency-labs/solidcraft](https://github.com/tangency-labs/solidcraft); MitCAD repository:
[mitcad/Mitcad](https://github.com/mitcad/Mitcad).

## The claim in the comments

"MitCAD can import Fusion files with their history." In the video we said that bringing the history
across through the file had been tried for SolidCraft and not merged. Below is what the record shows.

## F3D import attempts in SolidCraft

Three pull requests read `.f3d` files directly; a fourth took the Fusion API route. None was merged.
As of SolidCraft 0.57.0 there is no F3D or F3Z importer (maintainer triage on
[#27551](https://github.com/tangency-labs/solidcraft/issues/27551)).

| PR | Author | Opened → closed | What it did | Outcome and stated reason |
|---|---|---|---|---|
| [#1410](https://github.com/tangency-labs/solidcraft/pull/1410) | acbrazzl | 2026-10-15 → 2026-10-15 | Migration tools through Fusion's public scripting API (no file decoding): geometry, parametric timeline, golden suite | Closed by agreement: the exporter lives in its own repository, with a Python writer offered a home under the maintainer's account. This toolkit is built on it. |
| [#1613](https://github.com/tangency-labs/solidcraft/pull/1613) | wdunn001 | 2026-10-16 → 2026-10-17 | Open `.f3d`/`.f3z` as geometry (B-rep to STEP, mesh fallback) through vendored parts of cadmpeg | Closed. oursland: the project implements only formats with a public specification, and vendoring cadmpeg does not change that. bherbruck: the cadmpeg registry treats the Fusion codec as a commercial feature, and Autodesk-format decoding stays out of the main app; a separate helper app or a plugin (#1221) would be welcome. |
| [#1709](https://github.com/tangency-labs/solidcraft/pull/1709) | CypherNaught-0x | 2026-10-16 → 2026-11-13 | Editable feature history from `.f3d`, with "prefer editability / prefer correctness" recovery (issue [#1708](https://github.com/tangency-labs/solidcraft/issues/1708)) | Closed as one of the older PRs that had gone quiet or drifted from main; a fresh PR against main was invited. |
| [#12088](https://github.com/tangency-labs/solidcraft/pull/12088) | deece | 2026-11-04 → 2026-11-09 | Read `.f3d` and replay timeline features, behind an opt-in `f3d` feature flag (issue [#2346](https://github.com/tangency-labs/solidcraft/issues/2346)) | The maintainer first wrote "Once it's clean and CI is green I'll merge it"; later the same day, after the rebase passed CI: "I've decided not to take it into SolidCraft." No reason given; the author and another user asked for one (the last on 2026-11-14). |

A related decision: [#1278](https://github.com/tangency-labs/solidcraft/issues/1278) (Inventor files,
closed as not planned on 2026-10-15): the formats are "proprietary and closed. There's no public
specification… an open project can't ship" Autodesk's libraries; STEP export is recommended instead.
SolidCraft's build of cadmpeg compiles in open formats only; its codecs for f3d, sldprt, Inventor,
CATIA, Creo and NX are left out (`crates/cadmpeg/Cargo.toml`).

Related open issues: [#200](https://github.com/tangency-labs/solidcraft/issues/200) (F3Z import),
[#1708](https://github.com/tangency-labs/solidcraft/issues/1708),
[#2346](https://github.com/tangency-labs/solidcraft/issues/2346),
[#9242](https://github.com/tangency-labs/solidcraft/issues/9242),
[#16576](https://github.com/tangency-labs/solidcraft/issues/16576),
[#27551](https://github.com/tangency-labs/solidcraft/issues/27551) (points to MitCAD).

**Reading:** "tried at least twice, never merged" holds (three direct attempts). The reason on
record is policy, not feasibility: no reverse-engineered Autodesk formats in the main app, and a
pointer to plugins or a separate converter instead. Importer plugins were merged later, and F3D
importer plugins now exist, one of them listed on SolidCraft's own Workshop (see
[`02-solidcraft-state.md`](02-solidcraft-state.md), section 4).

## What MitCAD says its importer does

From its [import README](https://github.com/mitcad/Mitcad/blob/main/core/import/README.md)
(read 2026-12-09, release v0.84.0):

- The `.f3d` importer **replays the design's history as MitCAD features, checks each step against
  the bodies stored in the file, and brings in what it cannot replay as the stored bodies.**
- It also reads Inventor `.ipt`/`.iam`, FreeCAD `.FCStd`, IFC, `.rvt`, `.3dm` and SolidCraft's own
  `.sc`/`.solidcraft` files.
- The documentation lists known failure classes, fallbacks and undecoded parts of the format
  (`core/import/docs/f3d*.md`).
- A command-line import with a JSON report exists:
  `mitcad-cli import-f3d part.f3d [--save …] [--report report.json] [--no-fallback] [--no-compare] [--time-limit S]`.

Project facts on 2026-12-09: created 2026-10-04, MIT license, 714 stars, releases close to daily
(v0.82.0 on 12-05, v0.83.0 on 12-06, v0.84.0 on 12-08).

**What this means for the test:** the claim is true in the sense that MitCAD reads and replays the
history. How much of a real design's timeline it replays, rather than replacing it with stored
bodies, is what the comparison measures.
