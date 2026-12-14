# MitCAD comparison

Viewers of the migration video pointed to [MitCAD](https://github.com/mitcad/Mitcad) several times:
it opens Fusion `.f3d` files, and its importer is said to read the design history as well. This
folder records how we checked that claim on a real hub of 215 designs, and what we found, so that a
follow-up video can answer the comments from measurements rather than impressions.

The comparison is meant to be fair to both tools. Where they work differently, this says so, and
every number names the version it came from.

## Documents

| File | What it holds |
|---|---|
| [`LOG.md`](LOG.md) | Dated journal: every step taken, every version installed, every run and its result. Newest at the end. |
| [`01-background.md`](01-background.md) | Fact check: the F3D import attempts in SolidCraft and why none was merged, and what MitCAD says its importer does. |
| [`02-solidcraft-state.md`](02-solidcraft-state.md) | SolidCraft at the time of the test: release, features, plugin system, how plugins are distributed (the Workshop), plans, and the F3D importer plugins that exist. |
| [`03-method.md`](03-method.md) | How the comparison runs: inputs, commands, what is measured, grades, limits. |
| [`04-results.md`](04-results.md) | Results over all 215 designs: does each route match Fusion, how much history comes across, run times, limits. |
| [`06-community-sources.md`](06-community-sources.md) | Forum threads and articles read in full in the browser, with verbatim quotes and our translations. |
| [`05-solidcraft-and-mitcad.md`](05-solidcraft-and-mitcad.md) | The two projects side by side: origins, shared code, people, what each says of the other, media coverage, community reception, controversies, adoption. |
| [`07-physcad.md`](07-physcad.md) | PhysCAD, the third alternative named in the comments: what it is, its F3D import (Labs), whether it could run through our test, reception. Desk research only. |
| [`08-video-outline.md`](08-video-outline.md) | Draft chapter outline for the follow-up video, built from the results so far; open items marked. |
| [`09-demo-plan.md`](09-demo-plan.md) | The demo takes to record (four designs whose parameter change is visible), the files prepared for them, and who does what. |

## Ground rules

- **Design data stays out of the repository.** Designs are numbered (design 1, 2, …). The mapping
  from number to name, the raw MitCAD reports and the imported files live outside the repository,
  in `~/cad/mitcad-compare/`.
- **Versions are pinned.** MitCAD releases almost daily. Each run records the MitCAD version,
  SolidCraft version and the date; MitCAD's automatic update is switched off for the test.
- **Fusion is the reference.** Both tools are compared with Fusion's own measurements (volume, area,
  body count from `manifest.json`; per-step volume and bounding box from `ExtractTimeline`), not with
  each other and not with the bodies stored in the file.
- **A matching shape is not a matching history.** MitCAD falls back to the file's stored bodies
  where it cannot replay a feature, so a correct-looking result may have no editable history. Every
  design is therefore run twice, with and without the fallback.
