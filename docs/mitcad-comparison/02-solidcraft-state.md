# SolidCraft at the time of the test

Researched 2026-12-09, mostly from GitHub (`tangency-labs/solidcraft`, `main` at `2d0d3d4b`). "SC"
below is `https://github.com/tangency-labs/solidcraft`. Items marked *(checked)* were confirmed
first-hand while writing this; the rest come from the cited source and were not re-run.
SolidCraft changes daily: read every number here as "on 2026-12-09".

## 1. The project

| | |
|---|---|
| Latest release | **v0.59.0**, 2026-12-08 (SC/releases/tag/v0.59.0) |
| Release pace | 131 releases since v0.1.0 on 2026-10-09; 37 numbered releases since 2026-11-09. ROADMAP.md: "Releases ship daily", through the in-app updater. The design file format number has gone up with each release (79 in 0.56 → 84 in 0.59). |
| Size | 20,645 stars, 2,970 forks, 740 contributors |
| Activity, last 30 days | 6,278 issues opened, 6,906 closed; ~93 % of PRs closed in the window were merged (7,829 merged, 571 closed unmerged) |
| Backlog | 4,998 open issues, 836 open PRs |
| Licence | MIT OR Apache-2.0 for the code (README, NOTICE); the name and logo under a separate LICENSE-BRAND |
| Lead | bherbruck: makes the merge and close decisions, funding goes to his Sponsors/Ko-fi. The kernel (`solidcore/`, a Rust port of NVIDIA's USD BRep SMLib) needs approval from a two-person team. |
| Governance | CONTRIBUTING.md with clean-room rules; RFCs in `docs/rfcs/`, all 12 still *Draft* |

Recent releases in one line each:

- **0.59.0** (12-08): break views and Check Drawing, loft to a point with guide rails, STEP keeps
  long rational splines, faster shell on lofts.
- **0.58.x** (12-07/08): Annotate tab (3D GD&T), G0–G3 continuity for lofts and fillets, STEP AP242
  PMI export, drag in Assemble mode.
- **0.57.0** (12-06): linked part/assembly/drawing files, 3D notes, faster fillet edits, KiCad
  boards.
- **0.56.0** (12-05): a 5,484-feature design opens in 34 s instead of 198 s; sheet-metal jog,
  thickness analysis, overhang highlight.
- **0.55.0** (12-04): GD&T on drawings; imported STEP parts load from the kept import.

### What a Fusion user finds

Source: SC/blob/main/docs/features.md, docs/book/src/guide/files.md, ROADMAP.md.

- **Has:** sketch with constraints and 3D sketches; extrude, revolve, loft, sweep, coil, fillet,
  chamfer, shell, draft, holes, threads, patterns, mirror, split; surfaces; parameters and
  configurations; components and joints, motion studies, exploded views; drawings (GD&T, fits,
  break views in 0.55–0.59; ROADMAP.md still says "not in the app yet" and looks out of date);
  sheet metal with flat pattern; welds; rendering; MCP server and in-app agent chat.
- **Doesn't have:** CAM ("There is no CAM in SolidCraft yet", ROADMAP); FEA/thermal simulation
  (open plugin research requests SC/issues/1620, 1623).
- **Files:** STEP, IGES, 3MF, STL, OBJ, glTF, OpenUSD, DXF/SVG, Rhino `.3dm` and FreeCAD `.FCStd`
  (through cadmpeg).
- **Not in the app as of 0.59.0: F3D/F3Z.** cadmpeg is built "open formats only… codecs for
  commercial formats (f3d, sldprt, inventor, catia, creo, nx) are not compiled in"
  (SC/blob/main/crates/cadmpeg/Cargo.toml); a test asserts `.f3d` is not recognised.

### Stability

Open issues on 2026-12-09: 301 with "crash" in the title (many automatic reports), 18 with
"regression", 4 at priority P0, 290 at P1. Recent regressions still open include SC/issues/29142
(booleans on a hollow loft, 0.58.0) and 27204 (STEP torus volume, 0.55.0). SC/issues/24948
(STEP evaluation up to 40× slower in 0.53, reproduced with Fusion conversions) was fixed by 0.57.0.

## 2. The plugin system

Source: SC/blob/main/docs/plugins.md, docs/book/src/dev/plugins.md, docs/rfcs/0002-plugins.md.
RFC 0002's section "What exists today" (§7) is out of date; the PRs and docs are the reference.

- **What a plugin is:** a `.zip` with a `plugin.json` manifest and one WebAssembly component, run
  in wasmtime. Any language that compiles to a WASM component; Rust is documented first, TypeScript
  through `jco componentize`.
- **What it can do:** the same JSON command surface the MCP server exposes, through
  `run(command, args)`. Entry kinds: commands in menus and the ribbon, **importers** (File › Open,
  drag and drop), exporters, host-drawn dialogs, docked panels, workspaces, live "screens", themes
  and shaders, long jobs with progress. A plugin ships no UI code; the host draws it.
- **Agents:** every enabled plugin entry is also a tool for the in-app assistant and over MCP
  (`<plugin>.<entry>`; an importer appears as "Open .ext files with …"). SC/pull/18741.
- **Sandbox:** no WASI, no network (a manifest asking for `net` is refused), files only in folders
  the user approves, approvals bound to a hash of manifest and component, one run is one undo step.
- **Limits:** commands and exporters run with fuel, memory (128 MiB default) and time limits that
  the user can raise. **Importers have no limit since SC/pull/24819 (2026-12-01)**; only Cancel
  stops them. Open SC/pull/28922 would lift the limits for every plugin kind.
- **Not built yet:** parametric plugin features that re-run on rebuild (phase 3; "No custom
  `FeatureKind::Plugin` is introduced"), plugins in the browser build (phase 5), background
  plugins (phase 2a, specified only).
- **For authors:** three example plugins in SC/tree/main/docs/book/plugin-examples,
  `solidcraft-cli plugin check` / `plugin test`, a community template (AlpDmr/solidcraft-plugin-template).
  No SDK crate. The official `tangency-labs/solidcraft-plugins` repository is empty.

### Timeline

| Date | What | PR |
|---|---|---|
| 2026-10-14 | Plugin design issue opened (still open) | SC/issues/1221 |
| 2026-11-11 | RFC 0002 decisions | SC/pull/15110 |
| 2026-11-12 | Phase 1: sandboxed WASM host; install from `.zip` | SC/pull/15112, 15644 |
| 2026-11-16 | Phase 2: importer plugins open a file as a new design | SC/pull/16801 |
| 2026-11-18 | Plugins as assistant/MCP tools | SC/pull/18741 |
| 2026-11-22 | Exporters | SC/pull/18584 |
| 2026-11-25 | Update button for plugins from GitHub | SC/pull/18958 |
| 2026-11-27 | Signed Workshop index, `solidcraft://` "Open in SolidCraft" links | SC/pull/22834 |
| 2026-11-28 | Install from a GitHub URL; Workshop RFC 0017 merged as a draft | SC/pull/19594, 22332 |
| 2026-12-01 | Importers without size, fuel or time limit | SC/pull/24819 |

## 3. How plugins are distributed and installed

### Exists today

1. **The Workshop**, [workshop.solidcraft.io](https://workshop.solidcraft.io): the official site.
   Its index is Ed25519-signed and checked against a key built into the app, with expiry, sequence
   numbers (against replay), a revoke list and SHA-256 pins per file. *(checked: index fetched
   2026-12-09, sequence 542, 105 items: 43 plugins, 61 models, 1 parts library, **all tier
   "unverified"**, i.e. checked by machine, not reviewed by a person.)*
2. **"Open in SolidCraft" links** on Workshop pages open the desktop app, which shows tier, author,
   licence and permissions and asks before downloading or installing.
3. **Preferences › Plugins › Install plugin…** with a `.zip`, or a `.zip` dropped on the app.
4. **Preferences › Plugins › Install from URL…** with `owner/repo[@tag]` or a GitHub URL: the release
   must hold exactly one plugin `.zip`, checked against GitHub's SHA-256 digest; a banner says
   "Not in the Workshop, not reviewed". GitHub only (a GitLab/Codeberg version was closed).
5. **Updates:** for plugins that name their GitHub repo or came from a URL, the app checks at start
   and daily and shows "Update to x.y.z".
6. **Headless:** `plugin.install` (dry run first, then the approval hashes), `plugin.list`,
   `plugin.remove`, `plugin.grants`, `plugin.revoke`, from `solidcraft-cli` and MCP.
7. **Where they live:** Windows `%LOCALAPPDATA%\SolidCraft\plugins\<id>\`, macOS
   `~/Library/Application Support/SolidCraft/plugins`, Linux `~/.local/share/solidcraft/plugins`.
   Remove deletes the package and its grants; data saved in designs stays.
8. **Exceptions:** the Mac App Store build installs from files only (Apple guideline 2.5.2,
   SC/pull/26362); the browser build does not run plugins.
9. **Community lists:** tharje.github.io/solidcraft-plugins (search site, updated daily from
   GitHub), Xusr404/awesome-solidcraft-plugins.

Individual packages are **not** signed: a URL install relies on GitHub's digest over TLS.

### Planned or proposed

- **In-app Workshop browser:** SC/pull/23075, open.
- **Review tiers** (RFC 0017, Draft): *Official* (the project's own), *Community* (a reviewer reads
  the source and permissions, then signs it; CI-built assets and build attestations required),
  *Unverified* (machine checks only), plus a *Custom* banner for repos added by hand.
- **Network access** only ever for Official or Community plugins.
- Free items only, no payments.
- Who reviews and signs is an open question in RFC 0002.

## 4. F3D import through plugins

The maintainer's position since October: Autodesk-format decoding stays out of the main app, a
separate converter or plugin is welcome (SC/pull/1613). Since SC/pull/19372 the "unsupported file"
message itself points to importer plugins.

| Plugin / tool | Kind | State on 2026-12-09 |
|---|---|---|
| **[Dutchman](https://github.com/dutchman-cad/dutchman)** | SolidCraft importer plugin: `f3d`, `f3z`, `ipt`, `iam`, `sldprt`, `sldasm`, Solid Edge, `fcstd`, Onshape bundles | v0.5.1 (2026-12-06), Apache-2.0, 108 stars, needs SolidCraft ≥ 0.52.0; on the Workshop as "unverified". Its own description: "In active development, provided as is: keep a copy of your designs." *(checked)* Its top contributor (raykholo) also wrote phases 1 and 2 of SolidCraft's plugin host, and RFC 0002 uses "Open .f3d files with Dutchman" as its example. |
| [3Detalki/solidcraft-fusion-import](https://github.com/3Detalki/solidcraft-fusion-import) | importer plugin, `f3d`/`f3z` | v0.1.0, created 2026-12-06, 0 stars *(checked)*, needs ≥ 0.56.0 |
| cristiancarterm/f3d2solidcraft, queball1999/f3z-to-solidcraft, f3d-soft/fusion-to-solidcraft | standalone converters | not plugins; not tested |
| acbrazzl/fusion-to-solidcraft, fitb-greg/fusion-to-solidcraft, this repository | Fusion API route | read the design through Fusion itself, decode no file |

**An open tension, stated without judgement:** RFC 0017 §12 (Draft) says Workshop items "must follow
the rules the project follows", including that "import and export converters follow public
file-format specifications". Fusion and Inventor importers are listed on the Workshop as
"unverified" today. No maintainer statement reconciling the two was found.

## What this changes for the comparison

- "SolidCraft cannot open F3D files" is true of the app as shipped, but **not** of the app with a
  plugin installed from its own Workshop. The fair comparison therefore has three routes: MitCAD,
  SolidCraft + Dutchman, and this toolkit.
- The SolidCraft installed on the test machine is **0.41.0**, older than plugins (Dutchman needs
  ≥ 0.52.0). See [`LOG.md`](LOG.md) for the upgrade.
