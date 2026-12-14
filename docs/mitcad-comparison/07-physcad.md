# PhysCAD: a third Fusion alternative from the comments

Viewers named PhysCAD several times in the video comments. Desk research of 2026-12-14 (a research
agent, web pages only; nothing installed, nothing bought). Sources are listed at the end; claims
from other people that we did not check are marked as such.

## Which PhysCAD

The CAD program is **PhysCAD at physcad.io**. Two GitHub projects use the same name and are
something else: `PhysAGI/PhysCAD` (an agent framework, "Coming Soon", 2 commits) and
`Wheatthin420/physcad` (a "PhysCAD-like" Rust CAD/CAM).

## At a glance (verified on physcad.io)

| | PhysCAD |
|---|---|
| Maker | Physics Anonymous LLC, Orlando, Florida, "by one person" |
| Licence | proprietary, closed source; reverse engineering forbidden. Bundles Open CASCADE (LGPL), three.js, libheif |
| Price | $49.99 once, 12 months of updates, 3 machines per key; no subscription, no account; no trial mentioned |
| Releases | first listed v0.9.0 on 2026-11-05; latest v0.9.38 on 2026-12-14 (about one a day) |
| Platforms | Windows 10+ x64, macOS 13+, Linux (glibc 2.31+) |
| Kernel | Open CASCADE (first as WebAssembly, native by default since v0.9.32) |
| Stands out with | built-in CAM (adaptive, 3D scallop, 4th axis in Labs; posts for Tormach, Haas, LinuxCNC, GRBL) and a Labs structural/thermal analysis |

## F3D import

- **v0.9.18 (2026-11-22)**, under "Fusion (Labs)": open .f3d files directly. **v0.9.20 (2026-11-24)**:
  .f3z packages, sheet metal, "and more of the history rebuilt". So it rebuilds at least part of the
  history, as an experimental (Labs) feature.
- The docs are not in step: the user guide lists only STEP, BREP and mesh import, and the FAQ still
  says a Fusion export add-in is "in the works".
- *Claim, not checked:* a Hacker News user says the import reads the parametric history and is
  "about 80% there".
- Other imports: STEP (assemblies, names, colours), IGES, STL, OBJ, BREP; SVG, DXF and DWG into a
  sketch; FreeCAD .FCStd (Labs, v0.9.32). Nothing about SolidCraft's .sc or MitCAD's .mitcad.

**Decision (2026-12-14): no licence is bought; PhysCAD is not tested and appears only in the
video's outlook.**

## Could it run through our test?

- Documented: `--headless` (agents, batch exports, a server), `--mcp-port N`, `--open file.physcad`,
  `--help`, `--version`, `physcad update`. Headless mode needs a licensed machine (v0.9.6).
- There is no documented command that imports a file, sets a parameter and reports volumes, as
  `mitcad-cli` and `solidcraft-cli` have. Volume and area are documented only in the GUI.
- A third-party skill (`dnosal/physcad-skill`, for v0.9.35) describes an MCP server with 615 tools,
  including `inspect_body`. *Not checked.*
- **What this means for us:** testing PhysCAD on the 215 designs would need a licence ($49.99) and a
  harness that drives its headless MCP server. Whether that server can open an .f3d is not known.

## Relationship to SolidCraft and MitCAD

No evidence of shared code, a fork, shared people, or statements by the maker about either project.
PhysCAD and MitCAD both build on Open CASCADE, a third-party kernel. A third-party tool
(`LucDav16/atelier-pdm`, alpha) targets both SolidCraft and PhysCAD.

## Reception

- No press reviews found, and no independent benchmark that includes PhysCAD (it is not in the
  CAD ACID results of `05-solidcraft-and-mitcad.md`).
- Hacker News, "Has anyone tried PhysCAD?" (about 2026-12-07): one user happy with it and finds it
  faster than Fusion; others object that it is not open, and one calls it a vibe-coded project
  (*not verified*).
- Canadian Hobby Metalworkers (2026-12-02/03): mostly enthusiastic (CAD plus 3-axis CAM, Linux,
  perpetual licence); one user suspects it leans on open-source projects through AI and calls it a
  one-person show.
- punch!CAD forum (November 2026): "still missing quite a few features"; open source and community
  versus one person.
- *Reported, not read (the sites refused):* a Model Engineer thread argues whether it is
  cloud-based; the maker says there is no telemetry.

## Sources

physcad.io: home, /release-notes, /features, /guide, /p/faq, /download, /legal ·
news.ycombinator.com/item?id=50793775 · canadianhobbymetalworkers.com/threads/physcad.22263/ ·
forum.punchcad.com/t/looking-for-an-other-cad-app/8435?page=2 · github.com/dnosal/physcad-skill ·
github.com/LucDav16/atelier-pdm · github.com/PhysAGI/PhysCAD · github.com/Wheatthin420/physcad ·
not readable (403): model-engineer.co.uk/forums/topic/physcad/, bbs.homeshopmachinist.net (new
CAD/CAM products thread).
