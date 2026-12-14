# Community sources read in the browser

Read with Claude in Chrome on 2026-12-09, as a normal visitor. Quotes from the page text are
verbatim; translations from German are ours and marked as such. Reddit cannot be read this way
(Claude in Chrome refuses reddit.com); X only when signed in.

## Fabbaloo, 2026-10-20 (full text read, quotes now verbatim)

Kerry Stevenson, ["SolidCraft, a Free Autodesk Fusion Clone"](https://www.fabbaloo.com/news/solidcraft-a-free-autodesk-fusion-clone).

- "Autodesk had better look out: there is a clone of Fusion on the loose."
- "It is a fully open-source tool, vibe-coded using AI tools, and is freely available for download and use."
- "It's effectively a clone of Autodesk Fusion, although not including the more advanced features such as simulation."
- Hands-on: STEP from SolidCraft into Fusion and back both worked; "So it seems that you could in theory migrate your designs from Fusion to SolidCraft." (STEP only: no history.)
- Tested on macOS (the only build at the time). Tone: enthusiastic.

## FreeCAD forum: "FreeCAD vs SolidCraft" (German section)

[Thread](https://forum.freecad.org/viewtopic.php?t=108493), opened 2026-11-18 by thomas-neemann; on
2026-12-09: 600 posts, 60 pages, ~17,000 views. 44 posts mention MitCAD.

**Page 1 (2026-11-18/19):**
- hholgi: SolidCraft did in 8 weeks what took FreeCAD 15 years (our translation).
- **wmayer (FreeCAD founder), 2026-11-19** (our translation): the comparison doesn't hold; the AI used
  for SolidCraft must have been fed with code and knowledge produced by other projects, and FreeCAD
  did a lot of the pioneering. He also blames FreeCAD's own leadership for not cleaning up the code
  base, and expects "the big awakening" within a year at the latest.
- freecad-heini-1, 2026-11-19, claims (our translation) that "Werner Meyer" said MitCAD uses parts
  of the **closed-source** OpenCascade kernel. **Corrected the same day by wmayer himself:** "Nein,
  das hat er nicht. Was ich sagte, ist, dass Mitcad einen massiv gepatchten OCCT-Kernel verwendet."
  (OCCT is open source, LGPL-2.1 with an exception.) Do not repeat the original claim.
- **wmayer, 2026-11-19** (our translation): MitCAD's OCCT patches (e.g. reworked fillets that vanilla
  OCCT can't do) are too extensive and specialised to have been written in a few weeks; since
  MitCAD's code refers to tickets that don't exist on GitHub, he concludes the code must come from
  another project, "possibly" closed-source before, "possibly" with paid OCCT support. *His
  inference.* What we can verify: MitCAD's own docs cite a private tracker (`mitcad_private#198` in
  `core/import/README.md`), and the maintainer says the internal repository has "over 6,000 commits"
  (MitCAD #62). Both fit a private development history; neither shows where it began.

**MitCAD matches (newest first), 2026-12-03 to 12-07:**
- **wmayer, 2026-12-03:** posted an add-on ("cadconvert", unpacked into FreeCAD's `Mod/Part`) that
  lets FreeCAD open proprietary CAD formats through **cadmpeg** and **MitCAD** as external converters,
  and SolidCraft files through MitCAD ("Da Mitcad auch SolidCraft-Dateien laden kann, habe ich diese
  Unterstützung auch gleich eingebaut."). And: "So, jetzt können sich die SolidCraft-Entwickler warm
  anziehen" (roughly: "Now the SolidCraft developers had better dress warmly").
- thomas-neemann, 2026-12-04: it works ("ich bin total begeistert"); uses the new programs as
  converters into FreeCAD; finds MitCAD the more interesting converter (3D DWG, Revit `.rvt`,
  Inventor `.iam`).
- wsteffe, 2026-12-03 (in English): "…we are finally witnessing the rise of new open-source CAD
  projects (Solidcraft, and especially MitCAD) that are evolving very rapidly while paying close
  attention to user needs." and "FreeCAD will soon no longer be used by anyone and will fade into
  oblivion" unless the team is shaken up.
- freecad-heini-1, 2026-12-03 (our translation): SolidCraft will probably fill the gap left by Onshape's
  pricing, in half a year to a year; "in parallel there is MitCAD, which competes".
- Maecx, 2026-12-04: points to the **CAD ACID tests** (https://theironchef.github.io/cad-acid-tests/),
  a comparison of CAD programs on hard models where "Solidcraft und Mitcad ziemlich gut ab[schneiden]";
  notes the test's author is very active at SolidCraft, so both may optimise for it.
- **Maecx, 2026-12-05** (our translation): sees more risk with MitCAD than SolidCraft: "the whole
  development process is super intransparent and there is only one account working on the repo".
- **wmayer, 2026-12-05** (our translation): agrees; signs that much of MitCAD's code must have a prior
  history ("especially the patches for OCCT cannot have been developed only since the project
  exists"); PRs from others are not accepted even when confirmed to fix the problem, which "can
  mean" keeping a single copyright holder so the licence could be changed later; no names of the
  project leads anywhere; "a community will hardly be able to form". (His inference, not a fact.)
- UR_, 2026-12-05: the MitCAD maintainer writes on Reddit (**r/mitcad**) about the hardware
  permanently working on the project; wmayer: "Das bringt etwas Licht ins Dunkel".
- Maecx, 2026-12-05 (our translation), on SolidCraft: so many volunteers work on it with their own
  Claude accounts that commercialising it later would be hard, and its donation account looks well
  used.
- HarryGeier, 2026-12-07 (our translation): FreeCAD user since 0.15, unmoved by "the whole hype with
  SolidCraft, MitCAD…"; expects the vendors whose programs are copied to act eventually (cites
  Stratasys vs Bambu Lab); "157 new issues TODAY alone" at SolidCraft.
- leonardshelby, 2026-12-07 (our translation): a 365 MB engine STEP opens in SolidCraft in 10 s on a
  laptop, FreeCAD needs 4× as long.

**Older MitCAD matches, 2026-11-19 to 12-03 (our translations):**
- Hands-on tests by freecad-heini-1: SolidCraft 0.51.2 fails a 2 mm fillet on a fan cover that
  worked "a few versions ago"; MitCAD 0.75.0 does the fillet "effortlessly and fast" but fails a
  1.5 mm shell; FreeCAD does both (2026-11-28). MitCAD 0.65.0 can't fillet a sphere with a cylindrical
  cut; Purrametric can (2026-11-19).
- Other new projects named alongside: **Cadrs** (now with its own kernel), **Purrametric**,
  xwzCAD.
- freecad-heini-1, 2026-11-27: "Mitcad und SolidCraft konkurrieren - das kann nur gut sein"; FreeCAD
  should learn from their simplicity (merge Part and PartDesign, etc.).
- wmayer, 2026-11-27: the comparison can show what to improve in FreeCAD; criticises the project's
  "elders" ("the people who sit on the money") for doing nothing while competitors overtake it.
- 2026-12-01 to 12-03: wmayer and thomas-neemann work out how to drive MitCAD from the command line
  (`… cli import-dwg … --save a.mitcad`, `… cli export a.mitcad a.step`), which led to the add-on above.
- Release pace noted by users: "Damals hatte Mitcad Version 0.26. Heute haben wir Version 0.77."
  (2026-11-30).

## X (signed in, read 2026-12-09; counts as shown then)

**"mitcad", top posts:** all small (single-digit to ~20 likes, up to ~1.1k views). Mostly positive
first impressions:
- Crozius (@CroziusArtifact), Nov 21: "Seems all the hype goes to Solidcraft CAD these days, but
  there's also MitCad that's pretty good. The kernel seems better than what Solidcraft has."
- Graeme (@athousandproj), Nov 26: "It's a functional clone of Fusion 360, and I'm very impressed.
  It seems it's a 'vibe-coded' app - I have mixed feelings about that, but it's snappy, works well,
  not browser-based, and it works on Linux- the bit I love the most."
- Pocket MicroTechnics, Nov 4: "It already covers almost everything I need from Fusion 360 for my 3D
  prints."
- An automated HN digest account, Dec 9, frames the FreeCAD 26.3 release against "AI-native
  challengers like SolidCraft and MitCAD".

**"solidcraft" with at least 50 likes:** much larger reach.
- A Chinese-language post (translated by X), Nov 4, "CAD has been taken over by Agent!" on driving
  SolidCraft through MCP: ~1.1k likes, 84k views (the largest found).
- Deltahedra 3D (@Deltahedra3D), Oct 30, on SolidCraft 0.27.1: the same model recomputes in 1 s in
  FreeCAD and in 3 min in SolidCraft; "I know Solidcraft will improve fast, but with a better UI,
  FreeCAD would just crush everyone." ~930 likes, 41k views. (Version from five weeks earlier; the
  0.56 release notes report large rebuild speed-ups since.)
- Andrew Sink (@AndrewASink), Dec 7: "Quick SolidCraft review: … I would definitely be sweating if I
  was a legacy CAD vendor!"
- Brennen Herbruck (@bherbruckx, the lead) announces each release: 0.57 (Dec 6, ~494 likes, 23k
  views), 0.59 (Dec 9, ~297 likes, 7.9k views).

**Reading:** on X, SolidCraft's reach is one to two orders of magnitude larger than MitCAD's,
consistent with the GitHub numbers. Sentiment on both is mostly curious or positive; the critical
voices are about speed (older versions) and "vibe-coded".

## Leads to follow

- **r/mitcad** on Reddit (maintainer's post on contributors and hardware): Reddit is closed to the
  browser tool; read by hand.
- **CAD ACID tests**: done, see 05-solidcraft-and-mitcad.md, section "CAD ACID tests".
