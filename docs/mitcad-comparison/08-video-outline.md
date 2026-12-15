# Video outline (draft of 2026-12-14)

Working title: "You were right about MitCAD: 215 Fusion designs, three ways to bring them over".
Built only from results we have. *(pending)* marks what waits for the Fusion check or a rerun.
PhysCAD is not tested and appears only in the outlook.

## 1. Cold open (≈1 min)
- The comments on the last video, mentioning MitCAD again and again. Show a few, numbers only, no
  usernames unless they agree.
- The question: does MitCAD really bring Fusion designs over with their history, and how does that
  compare with my SolidCraft toolkit?
- Short answer up front: for this hub, MitCAD is clearly ahead.

## 2. Fact check: F3D import in SolidCraft (≈2 min)
- I had said this was tried "at least twice". It was four times: PRs #1410, #1613, #1709 and
  #12088, none merged (`01-background.md`).
- What SolidCraft offers instead: the plugin system, the Workshop, and the Dutchman plugin as the
  third-party F3D importer (`02-solidcraft-state.md`).

## 3. Who is MitCAD? (≈3 min)
- Origin, shared code and people, how both projects position themselves against Fusion (`05`).
- The FreeCAD forum debate: the founder's view of MitCAD's heavily patched kernel, his own
  correction of a false rumour, and what we can and can't verify (a private history of "over 6,000
  commits") (`06`).
- Other coverage: Fabbaloo, Hackaday, ModelRift, the Bambu forum, Hacker News, X.
- The CAD ACID tests as an outside view: SolidCraft 0.59.0 60/72, Fusion 60, MitCAD 0.81.0 55,
  SOLIDWORKS 2027 53, FreeCAD 26.3 46. Point out what that benchmark does and doesn't test.

## 4. The test set-up (≈3 min)
- 215 real designs from my hub, backed up as F3D, with Fusion's own STEP export as the reference.
- The routes and their pinned versions:
  - MitCAD 0.84.0, normal and history only (no stored shapes);
  - SolidCraft 0.59.0 with Dutchman 0.5.1;
  - SolidCraft 0.59.0 with my toolkit.
- How a result is judged: every body compared with Fusion's, within 0.1% in volume and area. 12
  designs can't be judged: 9 have no solid in Fusion, 3 have hidden bodies without a usable
  reference.
- Live demo: a MitCAD import with its per-step report (parametric, partial, fallback, skipped).

## 5. Lesson learned: my first measurement was wrong (≈2 min)
- The first pass looked bad for everyone. My reference covered only the top-level component, and I
  counted MitCAD's assemblies per part instead of per copy.
- Fixed it by comparing each body against Fusion's STEP export, and checked that SolidCraft
  measures Fusion's STEP to within 0.02%.
- Why this matters: "matches" has to be measured, not eyeballed.

## 6. Results: does the shape match Fusion? (≈3 min)

| | MitCAD | MitCAD history only | Dutchman | Toolkit |
|---|---|---|---|---|
| matches (of 203) | **192** | 114 | 165 | 175 |

- Where each one fails, and the 2 designs nobody gets right.
- Caveat: a matching shape doesn't mean a matching history. MitCAD fills in the steps it can't
  replay with the shapes stored in the file, and says so for each step.

## 7. Results: how much real history comes across? (≈3 min)
- History alone reproduces Fusion in **114** designs with MitCAD, **29** with my toolkit and **9**
  with Dutchman.
- Dutchman mostly imports the finished shape: 1,161 of 4,626 features rebuilt.
- My toolkit "freezes" the steps it can't translate (1,595 of them) as fixed shapes.
- Run times: MitCAD 3.2 h, Dutchman 1.9 h. My toolkit takes many hours, because it checks every
  step live against Fusion.

## 8. Is the history editable? The parameter test (≈3 min)
- 20 changes to user parameters across the 10 designs that have them. Fusion itself is the
  referee: it applies the same change and exports STEP (18 changes count; the 2 in one design
  change nothing in Fusion either).
- Of 18, Fusion's changed part comes out of MitCAD in **5** (history only) or **4** (normal import),
  out of my toolkit in **0**, out of Dutchman in **0**.
- MitCAD follows most changes, but 10–11 come out wrong, often with failed features. Its normal import
  can't follow at all where a step fell back to stored shapes (design 208): a frozen shape stays
  frozen.
- My toolkit: **0**. It declares the parameters, but the features carry plain numbers. An honest
  own goal.
- Wider test, sketch dimensions in 40 more designs: MitCAD 8 of 27 right, Dutchman 3, toolkit 0
  (it doesn't carry them). Over both tests, MitCAD gets 13 of 42 clean edits right.
- Dutchman: the parameter is often not in its file at all, or the change is refused.
- Takeaway: "imports with history" is not the same as "you can keep designing". Even the best route gets under a third of these edits right.
- Demo: design 207 or 208, `numX` 8 → 6, in Fusion, MitCAD and SolidCraft side by side.

## 9. What my toolkit gets wrong, and what's next (≈2 min)
- Four gaps: outdated `.sc` files, no body-count check, a tolerance that's too loose, and
  parameters that drive nothing.
- The first 0.59.0 run used older translator code. Rebuilt with the current code: 175 of 203
  match (was 171), none got worse. History alone still reproduces 29; the gap to MitCAD's 114 is
  real, not old code.
- Whether to fix it, or point people to MitCAD for import and SolidCraft for its plugins and
  ecosystem.

## 10. Conclusion and outlook (≈2 min)
- Fair verdict: for moving Fusion designs with history, MitCAD is the strongest route today.
  SolidCraft has no built-in F3D import, and its plugin routes lag behind.
- Both projects release almost daily, so results are pinned to these versions.
- Outlook: PhysCAD (closed source, $49.99, experimental F3D import; `07-physcad.md`). Maybe a
  follow-up.
- Call to action: which designs or features should I test next?

## Still to do before recording

- Spot checks of a few "only one route misses" designs, as B-roll.
- Screen recordings of the MitCAD and SolidCraft demos.
