# Method

Draft, 2026-12-09. Changes to the method are noted in [`LOG.md`](LOG.md) with their reason.

## Inputs

- The step-2 backup (`ExportAllDesigns`): 215 designs, one `.f3d` each, and `manifest.json` with
  Fusion's volume, area and body count per design.
- The step-3 timelines (`ExtractTimeline`): per-step volume, area, body count and bounding box,
  where the extraction measured each step.
- The step-4 results of this toolkit (`rebuild-report.json`), for the side-by-side table.

## Three routes

Decided 2026-12-09 (see [`LOG.md`](LOG.md)):

| Route | Tool | Reads | Batch runs with |
|---|---|---|---|
| 1 | **MitCAD** 0.84.0 | the `.f3d` file, offline | `mitcad-cli import-f3d` |
| 2 | **SolidCraft 0.59.0 + Dutchman** 0.5.1 | the `.f3d` file, offline | `dutchman <f3d>` (the standalone converter; the plugin is the same converter inside SolidCraft, shown in the video) |
| 3 | **This toolkit** on SolidCraft 0.59.0 | Fusion, through its API | `timeline_to_solidcraft.py` |

All three are measured the same way against Fusion (below). Routes 2 and 3 produce SolidCraft
designs, so the same `solidcraft-cli` measures both.

### Dutchman specifics (from its README and `docs/solidcraft-plugin.md`, v0.5.1)

- For `.f3d` it writes "feature history when every feature maps". It replays the written history
  in `solidcraft-cli` and compares it with the original geometry (volume within 1e-4, tolerances
  stated per report in `verification_tolerances`). A history that matches becomes the visible model;
  one that does not "stays hidden beside the original geometry". So, as with MitCAD, a correct-looking
  result may be the file's stored bodies: we check which one is visible.
- The plugin option *Keep editable history* (default on) keeps the mapped features beside the original
  geometry; *Include hidden bodies* (default off) also brings in hidden shapes. We use the defaults.
- **Version handicap:** v0.5.1 supports SolidCraft 0.52 to 0.55 and targets 0.52 by default; "0.58
  support is newer than v0.5.1". A feature that needs a newer SolidCraft than the target keeps its
  original shape. We run 0.5.1 as released, record its target version, and, if it differs, also the
  nightly that supports 0.58+.
- A design is stopped after 20 minutes without progress (60 in all); `DUTCHMAN_DESIGN_TIME_LIMIT`
  raises it. Recorded with every run, like MitCAD's `--time-limit`.

## Runs per design (MitCAD)

| Run | Command | Question it answers |
|---|---|---|
| A, default | `mitcad-cli import-f3d <f3d> --save <out> --report <report.json> --time-limit S` | Does the design open, and does the result match Fusion? |
| B, pure replay | the same with `--no-fallback` | Does the replayed history alone reproduce the design? |

Then `mitcad-cli info <out> --json` reads back each result: the timeline with each feature's status,
and per body the volume, area and bounding box.

### What MitCAD's own import report gives (from `mitcad-cli` 0.84.0 usage)

- Per timeline item one of **parametric, partial, fallback, skipped**, and the final bodies against
  the file's. An item that cannot be replayed becomes a base feature holding the file's bodies.
- `--accept-deviations none` is the default: an item that replays but deviates from the file takes
  the file's bodies, so "parametric" in the report means it replayed *and* matched. The report lists
  each deviation and how far off it is.
- `--retry-bodies keep` (default): a failed item is retried on the file's stored bodies, keeping
  imported bodies that match. Bodies kept and replaced are named in the report.
- `--time-limit S`: after S seconds the **remaining items take the file's bodies**. A tight limit
  therefore inflates the fallback count; we record the limit with every run and set it generously.
- `--count-items` counts timeline items without importing (the denominator).
- `--set name=expr` changes a parameter and recomputes before saving: the parametric test of item 6
  below, from the command line.
- `--bodies-only` imports the bodies without history: the baseline against which "history" is
  worth something.

## Measured per design

1. **Opens:** import finished within the time limit, without a crash.
2. **Shape:** volume, area and body count against Fusion's, relative tolerance 1e-3 (the tolerance
   this toolkit uses, set from a control part).
3. **History:** timeline steps replayed as features, replaced by stored bodies, or left out, from the
   import report.
4. **Parameters:** user parameters and model parameters carried across, against Fusion's count.
5. **Per step** (where the report maps features to Fusion timeline items): first step whose
   volume or bounding box differs from Fusion's.
6. **Still parametric** (sample of designs): change one user parameter in both tools and check that
   the design rebuilds and changes as Fusion's does.

## Grades

The same words as this toolkit's `rebuild-report.json`, so the two can sit in one table:
`exact` (whole history replayed, shape matches), `exact-with-frozen-steps` (shape matches, some
steps are stored bodies), `imported-as-is` (shape matches, no usable history), `volume-mismatch`,
and no grade (did not open or timed out).

## Fairness notes

- MitCAD reads the file offline and needs no Fusion licence. This toolkit drives Fusion through its
  public API: it needs a licensed Fusion and hours of unattended extraction, and decodes nothing.
- MitCAD checks itself against the bodies stored in the file. Here both tools are checked against
  Fusion's own measurements instead.
- MitCAD changes daily; results hold for the version named with them.
