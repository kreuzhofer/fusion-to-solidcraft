# Demo recordings: plan (2026-12-14)

**Roles.** This session documents, prepares and records the demos. The `crosslink-channel` session
owns the final video plan, the edit and the overlays, and takes the screenshots of viewer comments.

**Files.** Everything a recording needs is in `~/cad/mitcad-compare/demo/<letter>-dNNN/` (local
only; the design names are in `demo/DESIGNS.txt`, not in the repo):
- `fusion.f3d`: the backup, to open in Fusion or import into MitCAD live;
- `mitcad-unchanged.mitcad` and `mitcad-nofb-unchanged.mitcad`: MitCAD's normal and history-only
  imports, ready to open if the live import is too slow for the take;
- `mitcad[-nofb]-<param>=<value>.mitcad`: the same after the change, made by `--set` (the expected
  end state of each take);
- `toolkit.sc`: what the toolkit delivers to SolidCraft 0.59.0;
- `fusion-<param>=<value>.step`: Fusion's own result after the change (the referee).

**Chosen for a visible change**, not for being typical. The sample is the 10 designs with user
parameters; the counts are in `04-results.md`.

| Take | Design | Change | Fusion | MitCAD normal | MitCAD history only | Toolkit | Dutchman | Shows |
|---|---|---|---|---|---|---|---|---|
| A | 203 (tray) | wall thickness 2 → 3 mm | +26 % volume | right | right | stays | stays | the good case: edit in MitCAD, same part as Fusion |
| B | 207 (plate with a hole grid) | cells across 8 → 6 | −25 %, plate narrower | right | right | stays | stays | a count parameter driving a pattern |
| C | 208 (a variant of 207) | cells across 8 → 6 | −22 % | **stays** | right | stays | stays | the fallback trap: a step taken from stored bodies stays frozen |
| D | 66 (storage bin) | width 1 → 2 units | +80 %, bin twice as wide | wrong, 13 features fail | wrong, 16 fail | stays | parameter missing | the limit: even MitCAD breaks on a real edit |

Also checked and usable: wall thickness of design 207 (1.2 → 2 mm, MitCAD right; the toolkit's
rebuild stops at a hole). The pegboards (204–206, rows 6 → 4) look strong but go wrong in MitCAD
and fail a chamfer in Fusion too, so they are not clean examples.

## Each take

1. **Fusion:** open `fusion.f3d`, Modify → Change Parameters, set the value; show the part. Close
   without saving.
2. **MitCAD 0.84.0:** import `fusion.f3d` (or open `mitcad-unchanged.mitcad`); show the import
   report (parametric / partial / fallback / skipped). Change the same parameter in its parameters
   dialog. Compare with `mitcad-<param>=<value>.mitcad`; MitCAD documents `--set` as the same edit
   as one made after the import. If the GUI gives something else, stop and tell me.
3. **SolidCraft 0.59.0:** open `toolkit.sc`, change the parameter; the part stays as it is (take D:
   only the toolkit declares it, nothing uses it).
4. Optional overlay data: volumes before and after per route (`04-results.md`, `param/judged.json`).

For take C, open both MitCAD files: the normal import does not change and the history-only import
does. For take D, show the failed features in MitCAD's timeline next to Fusion's clean result.

## Not recorded

- PhysCAD: no licence will be bought (decided 2026-12-14). It stays as the outlook, from desk
  research (`07-physcad.md`).
