# SolidCraft and MitCAD: how the two projects relate

Researched 2026-12-09 from GitHub (`gh` API) and the web. Items marked *(checked)* were confirmed
first-hand while writing; "claim" marks what someone said and could not be verified. Statements
about people are limited to what they wrote publicly.

## At a glance

| | SolidCraft | MitCAD |
|---|---|---|
| Repository | [tangency-labs/solidcraft](https://github.com/tangency-labs/solidcraft) (started as `bherbruck/solidcraft`) | [mitcad/Mitcad](https://github.com/mitcad/Mitcad) |
| Created | 2026-10-07 (first release v0.1.0 on 10-09) | 2026-10-04 (first release v0.1.0 on 10-06) |
| Licence | MIT OR Apache-2.0 (name and logo separate) | MIT |
| Language, UI | Rust, egui/wgpu | C++17 / Qt 6 with Rust crates |
| Geometry kernel | own: `solidcore`, "started as a port" of NVIDIA's SMLib from USD BRep (Apache-2.0); the first kernel was the `truck` crates | OpenCascade (OCCT 8.0.1), linked, with patches ("1,070 patches", claim by the maintainer, issue #62) |
| Public history | ~35,300 commits, 741 contributors, PRs merged in public | one snapshot commit per release by "Mitcad developers"; PRs are not merged; "over 6,000 commits" internally (claim, issue #62) |
| Public contributors | 741 | **one login, `mitcad`** *(checked)* |
| Stars (2026-12-09) | ~20,600 | ~714 |
| Releases | 131 (v0.59.0 on 12-08) | 90 (v0.84.0 on 12-08) |
| Native file | `.sc` / `.solidcraft` | `.mitcad` |
| Opens the other's files | no (request open: [#18548](https://github.com/tangency-labs/solidcraft/issues/18548)) | yes, `.sc`/`.solidcraft` with history |
| Fusion `.f3d` | not in the app, by policy; through plugins (Dutchman) | built in, with history replay |
| AI in development | CONTRIBUTING.md: "Much of SolidCraft so far was written by AI coding agents (Claude) working in parallel… with a human setting direction"; the first commit has a Claude co-author trailer | CLAUDE.md in the repo; README accepts AI-written issues (named minimum models); the maintainer describes "multi-agent continuous integration" with "multiple commits per minute" (issue #62) |

## Shared code

- **Neither is a fork of the other.** Neither repository has a GitHub parent; MitCAD's first release
  is a day older than SolidCraft's repository.
- **MitCAD contains code adapted from SolidCraft** *(checked)*:
  [`third_party/solidcraft/`](https://github.com/mitcad/Mitcad/tree/main/third_party/solidcraft)
  holds `format.rs` (SolidCraft's file-format upgrade steps, from release v0.45.0), `cam.rs`,
  `mesh_convert.rs` and `plastic.rs` (from commit `0b787f8e`, 2026-10-19), with both licence texts,
  source commits and "used under MIT". This is what lets MitCAD open SolidCraft files. Licensed
  and attributed as the licence asks.
- **Nothing from MitCAD in SolidCraft:** a code search for "mitcad" finds nothing.
- **Kernels differ by policy:** SolidCraft's AGENTS.md forbids reading OpenCASCADE, FreeCAD and other
  GPL/LGPL code; MitCAD is built on OCCT.
- **cadmpeg** ([cadmpeg/cadmpeg](https://github.com/cadmpeg/cadmpeg), Apache-2.0, a clean-room
  reader/writer library for CAD formats): SolidCraft uses it (open formats only). MitCAD does not use
  its code; its docs say its `.ipt` and `.f3d` readers were "cross-checked with the public format
  notes of the cadmpeg project (CC BY 4.0)". cadmpeg's top committers include `raykholo`, also
  SolidCraft's #3 contributor and Dutchman's main developer.

## People

- No GitHub login appears in both projects' commit histories (MitCAD's public history has one
  author). So nobody can be seen moving between the two in commits.
- Four logins appear on both sides more loosely (SolidCraft commits and MitCAD issues or PRs):
  `MisterMakerNL`, `BrunIF`, `cyryllo`, `morphogenetic2`. Their activity windows overlap or are close;
  this shows people using both, not switching.
- The MitCAD maintainer says of themselves: "20 years of experience with Inventor and over 5 years
  with Fusion… The goal isn't to create a Fusion (or other software) clone"
  ([#4](https://github.com/mitcad/Mitcad/issues/4), 2026-10-24). Who is behind the account is not
  public.

## How they position themselves against Fusion

- **SolidCraft:** started as "SolveCraft… in the style of Autodesk Fusion" (first README, 2026-10-07)
  and "an open-source, clean-room reimplementation of Autodesk Fusion 360" (PR #56, 2026-10-10);
  renamed SolidCraft on 2026-10-12 (PR #389) and reworded from 2026-10-11 on to "an independent,
  open-source parametric 3D CAD application"; docs rewritten on 2026-10-19 (PR #2768) "to describe
  SolidCraft's own behaviour instead of comparing it to another product".
- **MitCAD:** the README never names Fusion; its "Why" says "the world still lacked a CAD
  application that is easy to use, imports a wide range of file formats and runs on Linux as well".
  `.f3d` import with history is listed from 0.1.0.

## What each says about the other

- **MitCAD on SolidCraft** (maintainer, GitHub issues):
  - 2026-10-22 ([#4](https://github.com/mitcad/Mitcad/issues/4#issuecomment-6345804651)): "MitCad is
    definitely nowhere near as well-known as SolidCraft. I've deliberately avoided promoting MitCad
    in the comments of their posts, because I genuinely respect what they're doing".
  - 2026-10-29 ([#62](https://github.com/mitcad/Mitcad/issues/62)): "SolidCraft went straight into
    developing its own geometry kernel, but the problem with that approach is that it can easily
    introduce bugs into even the most basic modeling operations", and on possibly using or forking
    `solidcore`.
  - 2026-11-15 (#62): options include to "maintain a hard fork of OCCT, use solidcore or develop our
    own geometry kernel".
  - The README lists SolidCraft files as opening "with their history".
- **SolidCraft on MitCAD:** no statement from maintainers found in README, release notes or docs.
  The only mention is a triage reply on #18548 ("SolidCraft 0.43.0 has no MitCad import command").

## Open questions

- Who is behind the `mitcad` account; MitCAD's real commit history is private.
- Who maintains cadmpeg (the organisation has no public members).
- How much of either codebase is AI-written beyond the projects' own statements.

## Media and community

**How the quotes were checked:** quotes from GitHub and Hacker News (Algolia API) are verbatim.
Hackaday, the Bambu forum and ModelRift quotes were checked word for word against the pages on
2026-12-10 *(checked)*; names and dates below come from that check. Botmonster and PBX Science were
read through a summarising fetch: **check against the page before putting one on screen**. Fabbaloo,
3DRuck and the FreeCAD forum blocked fetching: search snippets only. Reddit returned nothing and
blocks automated access: **to check by hand**.

### Articles

| Date | Outlet, headline | Gist | Tone |
|---|---|---|---|
| 2026-10-17 | Hackaday (Donald Papp), ["SolidCraft Is Parametric, Automation-friendly CAD For Desktop And Browser"](https://hackaday.com/2026/10/17/solidcraft-is-parametric-automation-friendly-cad-for-desktop-and-browser/) | Rust, timeline, desktop + browser + CLI + MCP; early | positive with caveats; 39 comments, split |
| 2026-10-20 | Fabbaloo (Kerry Stevenson), ["SolidCraft, a Free Autodesk Fusion Clone"](https://www.fabbaloo.com/news/solidcraft-a-free-autodesk-fusion-clone) | "effectively a clone of Autodesk Fusion", "vibe-coded using AI tools" (snippets) | positive |
| ~2026-10-21 | solidcraft.pro (unofficial site), ["Is SolidCraft a Fusion 360 clone?"](https://solidcraft.pro/blog/is-solidcraft-a-fusion-360-clone/) | clean-room rule exists, no audit: "there is a declaration, but no proof" | neutral |
| 2026-11-08 | Botmonster, ["…Fusion 360 alternative AI wrote in 10 days"](https://botmonster.com/ai/solidcraft-is-a-fusion-360-alternative-ai-wrote-in-10-days/) | Claude agents built it in ten days; 41–188 PRs merged per day; the author's 2 mm fillet test failed | balanced |
| 2026-11-17 | PBX Science, ["SolidCraft: An Open-Source, Pure Rust Parametric CAD That AI Agents Can Drive Through MCP"](https://pbxscience.com/solidcraft-an-open-source-pure-rust-parametric-cad-that-ai-agents-can-drive-through-mcp/) | "not yet a drop-in replacement" | neutral |
| Oct–Nov | 3DRuck, [several release articles](https://3druck.com/en/programs/open-source-alternative-to-fusion-solidcraft-receives-several-updates-per-week-14165341/) | release pace, Workshop launch | neutral |
| 2026-12-02 | ModelRift (no byline), ["SolidCraft vs MitCAD: an in-depth comparison of two new open-source CADs"](https://modelrift.com/blog/solidcraft-vs-mitcad/) ("We build ModelRift, an AI CAD tool") | SolidCraft 0.53 vs MitCAD 0.78, 10 agent-driven tasks (Gemini, one run each): all pass in both; SolidCraft faster on 7 of 10; MitCAD exact on curved-face chamfers. "Our take: MitCAD is the safer tool to model with today." / "SolidCraft is the better bet as a platform." *(checked)* | comparative |
| undated | clonesof.com, ["Mitcad: free Fusion 360 clone…"](https://clonesof.com/mitcad/) | listing; F3D history "according to the project" | neutral |

The press covers SolidCraft much more than MitCAD; MitCAD's coverage is mostly YouTube.

### YouTube (titles, dates, views read 2026-12-09; videos not watched)

- **SolidCraft:**
  - GA3D_._tech, "SolidCraft vs FreeCAD : le clone IA de Fusion 360", 10-15, 52.4k views.
  - Blender 3D Architect, 10-19, 29.2k views.
  - Optimal Printing Solutions 3D, "SolidCraft: A FREE Fusion 360 Rival?", 10-19, 15.9k views.
  - Andy's Tech Lab, 10-21, 12.7k views.
  - RB E-Motion, "I Tested the Free Fusion 360 Alternative as a CAD Engineer", 10-24, 49.9k views; the description says "early alpha… far from a polished piece of software".
  - Cad Build Fly RC, 11-02, 17.9k views.
  - 3D Jesus, "Fusion 360 Just Lost Me to This FREE CAD Tool!", 11-09, 37.3k views, "NOT sponsored".
- **MitCAD:**
  - Rick100, 10-27, 5.0k views.
  - Nathan Nagele, "MitCAD First Look", 11-11, 17.8k views.
  - Optimal Printing Solutions 3D, "Will MitCad Replace SolidCraft?", 11-20, 40.2k views.
  - **Print N Repeat, "Is This the Only FREE CAD Program You Need?", 11-26, 89.9k views** (the most viewed found).
  - Cad Build Fly RC, "Are These Free CAD Programs Finally Ready to Challenge Fusion 360?", 11-27, 9.1k views.

Links are in the research notes; collect them for the video description.

### Forums and Hacker News

- **Show HN** by bherbruck, 2026-10-13: 146 points, 52 comments *(checked)*
  ([HN 50064840](https://news.ycombinator.com/item?id=50064840)). Criticism of undisclosed AI
  authorship ("But you didn't, Claude did. Your commits display it.") and of how long CAD files must
  last; bherbruck: "If anyone wants to help out, feel free to point an agent at it."
- **"FreeCAD 26.3 released"**, 2026-12-07, 344 points, 223 comments, much of it about both
  ([HN 50790663](https://news.ycombinator.com/item?id=50790663)): "There's SolidCraft and MITCad now
  and they're a much better experience" (tverbeure); "Mitcad seems more complete than SolidCraft"
  (hexapus); "Solidcraft's parametric scheme is bodgy and won't scale" (dofm); "SolidCraft which is
  a vibecoded Fusion360. Which for me works well enough" (mastermage); on MitCAD: "No human looks the
  code beyond the initial specs and abstract decisions as far as I know" (nicce).
- **Bambu Lab forum**, 2026-10-21
  ([thread](https://forum.bambulab.com/t/free-open-source-modeling-program-fusion360-replacement/261366)):
  "Free open source modeling program Fusion360 replacement", ~140 posts, opened by Sebo3D1
  *(checked)*. For: local, no cloud; "Copyright protects code not features" (JonRaymond, #8).
  Against: "It is a direct rip of Fusion, it is hard to pin point things that are different."
  (CincinnatiDesigns, #3); "The developers claim is a clean room build, but I highly suspect their
  data is dirty." (CincinnatiDesigns, #17); "it's still a buggy piece of AI-generated code that
  isn't robust enough for serious use." (RetroSharky, #14). All 2026-10-21. No post mentions MitCAD
  (a few post ranges were only summarised).
- **Hackaday comments** (39) *(checked)*: "It's a vibe coded app so currently it's trash but soon
  who knows…" (Julien, 10-17); "Ah, more vibeslop. Cool. Anyway." (Ella, 10-18) against "The first
  commit on github was on Oct 7, just 11 days ago. Impressive." (tenbaht, 10-18) and "it has almost
  all functionality of fusion360 part design with a clear roadmap and releases every day." (Su Z,
  10-18).
- **FreeCAD forum**, "FreeCAD vs SolidCraft", 42+ pages
  ([thread](https://forum.freecad.org/viewtopic.php?t=108493)); not readable automatically.
- **MitCAD issue #4** "Thank you for this." (22 comments): "I find it less buggy than Solidcraft.
  That's not a criticism of Solidcraft."

**Recurring arguments.** For: Fusion-like workflow without cloud or account, free, fast releases,
AI-agent control. Against: AI-written code (quality, maintenance), kernel maturity (fillets,
chamfers), "clone" ethics, splitting effort away from FreeCAD.

### Controversies

- **F3D and SolidCraft PR #12088:** promised a merge "once it's clean and CI is green", closed the
  same day after CI was green, no reason given; the question is still unanswered. Issue #2346 (F3D
  import) is, per ModelRift, the most upvoted in the repository. See
  [`01-background.md`](01-background.md).
- **Clean room:** SolidCraft states it in AGENTS.md; critics call it unproven ("a declaration, but
  no proof"; "dirty data"). MitCAD makes no clean-room claim and decodes `.f3d` itself.
- **Brand licence:** SolidCraft's code is MIT/Apache, but its name, logo and icons need written
  permission ([LICENSE-BRAND](https://github.com/tangency-labs/solidcraft/blob/main/LICENSE-BRAND)).
- **Openness of MitCAD:** development is private, one commit per release, PRs not merged; a user
  complains in issue #1318 (2026-12-07) that "the AI is writing the same functions over and over".
- **Volume and review at SolidCraft:** November 2026 alone 7,226 PRs opened, 5,914 merged;
  review is supported by bots, rule changes need the lead's yes.
- **Autodesk:** no statement or takedown found (none in github/dmca for either project).
- **Plugins:** no security incident found.
- **Data loss:** only isolated minor reports in both projects.

### CAD ACID tests (independent-looking benchmark)

[theironchef.github.io/cad-acid-tests](https://theironchef.github.io/cad-acid-tests/)
([repo](https://github.com/theironchef/cad-acid-tests), Apache-2.0, read 2026-12-10). Eleven
deliberately hard parts and one assembly, 72 stages; a program scores the stages it passes before
the first failure (valid closed solids, body count, probe points, volume to 1e-5 with hand-derived
expected values; 300 s per stage). MitCAD runs headless through `mitcad-cli`.

| Program | Total | acid-1…11 |
|---|---|---|
| SolidCraft 0.59.0 | 60/72 | 8 8 5 3 3 6 5 7 6 3 6 |
| Fusion 2707.1.23 | 60/72 | 6 8 6 6 6 4 2 5 5 6 6 |
| MitCAD 0.81.0 | 55/72 | 4 3 5 6 5 6 3 7 4 6 6 |
| SOLIDWORKS 2027 SP0.0 | 53/72 | 8 3 5 4 3 6 5 4 6 3 6 |
| FreeCAD 26.3.0 | 46/72 | 3 3 5 6 4 3 2 4 4 6 6 |

- SolidCraft history: 0.30.1 → 20, 0.44.0 → 34, 0.50.0 nightly → 50, 0.55.0 → 60, 0.59.0 → 60.
  MitCAD: 0.78.0 → 48, 0.81.0 → 55 (not yet run on 0.84).
- MitCAD's failures are all "refused" (it raises an error); SolidCraft's include "wrong result"
  (acid-4, 7, 10) and a timeout (acid-3). For the video, a refusal is the safer failure.
- **Caveats:** the repo's own description says it scores "across SolidCraft releases and FreeCAD";
  it links SolidCraft issues and a `dutchman-cad/stress-corpus`. Who is behind `theironchef` is not
  stated; the FreeCAD forum says its author is very active at SolidCraft, so SolidCraft may be
  tuned to it (its score rose from 20 to 60 in the releases tested). Treat as a useful but not
  neutral benchmark. Not yet checked: TESTS.md, results files.

### People and switching

No maintainer or core contributor was found publicly moving between the projects or forking one.
Public switching is by users, for example "I moved to MitCad… because it opens also my old fusion
files" (Hackaday commenter brn, 2026-10-20, *checked*), and a MitCAD user who found it while "bitching about
SolidCraft not being able to read Fusion files" (MitCAD #4, 2026-10-26).

### Adoption (2026-12-09)

| | SolidCraft | MitCAD |
|---|---|---|
| Stars | 20,645 (≈3,300 on 10-17, ≈9,500 on 11-17, 19,588 on 12-02, from articles) | 714 (603 on 12-02) |
| Release downloads, all assets | 3,594,809 *(checked)* | 102,529 *(checked)* |
| Community | Discord ≈9,000 members | no Discord linked; maintainer: "over 2,000 daily users, but only around €50/month in subscriptions" ([#543](https://github.com/mitcad/Mitcad/issues/543), 2026-11-26) |
| Funding | GitHub Sponsors (23) and Ko-fi for bherbruck | Ko-fi |

Download counts include updaters and CI; they are not user counts.

### Still to check by hand

Reddit threads; 3DRuck full texts; Botmonster and PBX Science quotes; who is behind the `mitcad` account; why #12088 was closed.
