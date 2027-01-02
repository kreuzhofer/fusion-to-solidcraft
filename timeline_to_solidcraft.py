#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Translate a Fusion timeline (from ExtractTimeline.py) into a SolidCraft command script.

This is the part that makes a migrated part *editable* rather than a frozen solid. A STEP import
gives you geometry; this gives you the recipe -- parameters, sketches, and features that still
rebuild when you change a dimension.

    python timeline_to_solidcraft.py part.timeline.json -o part.json
    python timeline_to_solidcraft.py ~/cad/fusion-timeline --all      translate a whole tree
    python timeline_to_solidcraft.py part.timeline.json --verify      build it and report measures

Every step is either translated or recorded as untranslated with a reason. Nothing is dropped
quietly: a half-migrated part that claims to be whole is worse than one that admits the gap.
"""

import argparse
import collections
import glob
import hashlib
import itertools
import math
import json
import re
import os
import shutil
import subprocess
import threading
import time
import sys

HOME = os.path.expanduser("~")


def find_cli():
    """Locate solidcraft-cli: $SOLIDCRAFT_CLI, PATH, a local cargo build, a portable unzip, then the
    places SolidCraft's installers use on macOS and Windows."""
    env = os.environ.get("SOLIDCRAFT_CLI")
    if env and os.path.exists(env):
        return env
    exe = "solidcraft-cli.exe" if os.name == "nt" else "solidcraft-cli"
    found = shutil.which(exe) or shutil.which("solidcraft-cli")
    if found:
        return found
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in ("../../target/release", "../../target/debug"):
        p = os.path.join(here, rel, exe)
        if os.path.exists(p):
            return os.path.abspath(p)
    import glob
    for p in sorted(glob.glob(os.path.join(
            os.path.expanduser("~"), "tools", "solidcraft", "*", exe)), reverse=True):
        return p
    # where the SolidCraft installers put it
    if os.name == "nt":
        roots = [os.environ.get(k) for k in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)")]
        pats = [os.path.join(r, "Programs", "*olid*raft*", exe) for r in roots if r]
        pats += [os.path.join(r, "*olid*raft*", exe) for r in roots if r]
        pats += [os.path.join(r, "*olid*raft*", "*", exe) for r in roots if r]
    else:
        pats = ["/Applications/SolidCraft*.app/Contents/MacOS/" + exe,
                os.path.expanduser("~/Applications/SolidCraft*.app/Contents/MacOS/") + exe,
                "/opt/homebrew/bin/" + exe, "/usr/local/bin/" + exe]
    for pat in pats:
        hits = sorted(glob.glob(pat), reverse=True)
        if hits:
            return hits[0]
    return exe  # let the OS report it, with a name the user recognises


DEFAULT_CLI = find_cli()


def kill_tree(proc):
    """End a CLI process and what it started. On Windows solidcraft-cli.exe runs the work in a
    child solidcraft.exe; killing only the wrapper leaves the child running (an `eval` computes on
    to the end, an `mcp` session waits for input), each with gigabytes of memory."""
    if os.name == "nt" and proc.poll() is None:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.kill()
    except Exception:
        pass


def cli_run(cmd, timeout=None, capture_output=True, **kw):
    """subprocess.run with captured output, except that a timeout also ends the process tree.
    Raises subprocess.TimeoutExpired like subprocess.run."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    if capture_output:
        kw.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with subprocess.Popen(cmd, **kw) as p:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(p)
            try:
                p.communicate(timeout=30)
            except Exception:
                pass
            raise
        return subprocess.CompletedProcess(cmd, p.returncode, out, err)


# Fusion's FeatureOperations enum arrives as a number; these are its documented values.
OPERATION = {
    "0": "join", "1": "cut", "2": "intersect", "3": "new", "4": "new",
    "JoinFeatureOperation": "join", "CutFeatureOperation": "cut",
    "IntersectFeatureOperation": "intersect", "NewBodyFeatureOperation": "new",
    "NewComponentFeatureOperation": "new",
}

# FeatureExtentTypes.
EXTENT = {"0": "one_side", "1": "two_sides", "2": "symmetric"}

ORIGIN_PLANES = {"XY", "XZ", "YZ"}

# The origin planes expressed as frames, so a sketch's plane can be reasoned about uniformly.
PLANE_FRAMES = {
    "XY": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]},
    "XZ": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 0, 1]},
    "YZ": {"origin": [0, 0, 0], "x_dir": [0, 1, 0], "y_dir": [0, 0, 1]},
}

# Fusion stores lengths in centimetres; everything written here is millimetres.
CM_UNITS = {"cm"}
UNITS = {"mm", "cm", "m", "in", "ft", "deg", "rad"}


def order_parameters(params):
    """Define parameters before whatever uses them.

    Fusion lists user parameters in creation order, which is not dependency order -- a design can
    define "length = cutOut * 2" before "cutOut" exists. Emitting that order verbatim fails on the
    first forward reference, so sort dependencies first and leave genuine cycles in their original
    place for the engine to reject with its own message.
    """
    by_name = {p["name"]: p for p in params if p.get("name")}
    ordered, state = [], {}

    def visit(name):
        if state.get(name) == "done":
            return
        if state.get(name) == "visiting":
            return  # a cycle: leave it, the expression engine will report it properly
        state[name] = "visiting"
        p = by_name[name]
        for tok in re.findall(r"\b[A-Za-z_]\w*\b", p.get("expression") or ""):
            if tok in by_name and tok != name:
                visit(tok)
        state[name] = "done"
        ordered.append(p)

    for p in params:
        if p.get("name"):
            visit(p["name"])
    return ordered



SPLINE_POINTS = 33    # fit points drawn per spline (the timeline holds up to 400 samples)
LOCKSTEP_TIMEOUT_S = 300   # one build of the script so far (the step-by-step check)
VERIFY_TIMEOUT_S = 300     # the final build of the whole script; both set by --verify-timeout


class Skip(Exception):
    """This step cannot be rebuilt faithfully; say why rather than emit something wrong."""


_DIV_UNIT = re.compile(r"/\s*((?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(mm|cm|m|in|ft|deg|rad)\b")


def fusion_units(e):
    """Fusion reads a number with its unit as one quantity: "0.9 / 2 mm" divides by 2 mm.
    SolidCraft puts the unit on what comes before it, (0.9 / 2) mm, so an expression Fusion
    reads as a length came out a volume ("cannot subtract a length and a volume") or, in inches,
    another number. Such a divisor is put in brackets."""
    return _DIV_UNIT.sub(r"/ (\1 \2)", e) if isinstance(e, str) and "/" in e else e


def expr(v, default=None):
    """Prefer Fusion's expression over its number: the expression is what stays parametric."""
    if isinstance(v, dict):
        e = v.get("expression")
        if e:
            return fusion_units(e)
        mm = v.get("value_mm")
        if mm is not None:
            return "{} mm".format(round(mm, 9))
    return default


def op_of(step, default="auto"):
    o = step.get("operation")
    return OPERATION.get(str(o), default) if o is not None else default


# ---------------------------------------------------------------------------
# sketches
# ---------------------------------------------------------------------------

def plane_frame(sk):
    """Rebuild a sketch's plane from its own coordinate frame.

    Most sketches in real designs sit on construction planes or faces rather than on XY/XZ/YZ,
    and their identity cannot be carried across. Their *frame* can: Fusion's sketch transform is
    sketch space to model space, so its axes and origin define the plane directly, and the target
    accepts a plane given that way. This is what rescues the majority of real sketches.

    Fusion's matrix is row-major with the translation in the last column, and its lengths are in
    centimetres.
    """
    t = sk.get("transform")
    if not t or len(t) < 12:
        return None
    x_dir = [t[0], t[4], t[8]]
    y_dir = [t[1], t[5], t[9]]
    origin = [t[3] * 10.0, t[7] * 10.0, t[11] * 10.0]
    # A degenerate frame would silently place the sketch somewhere arbitrary.
    for v in (x_dir, y_dir):
        if sum(c * c for c in v) < 0.5:
            return None
    return {"origin": [round(c, 9) for c in origin],
            "x_dir": [round(c, 9) for c in x_dir],
            "y_dir": [round(c, 9) for c in y_dir]}


FLAT_Z_MM = 0.1     # a spline this close above its sketch's plane, all at one height, is drawn in it


def _flat(pts):
    """True when these sketch points lie in the sketch plane, or all at one height within
    FLAT_Z_MM of it. Fusion can keep a sketch's splines a few hundredths of a millimetre off
    the plane (0.023 mm on one sketch of 233 splines, its profiles at the same height) and
    finds its regions there; a spline with a third coordinate was left out, and the 45 regions
    of the sketch became one."""
    zs = [q[2] for q in pts if len(q) > 2]
    if not zs:
        return True
    if len(zs) != len(pts) and any(abs(z) > 1e-6 for z in zs):
        return False
    return abs(zs[0]) <= FLAT_Z_MM and all(abs(z - zs[0]) <= 1e-6 for z in zs)


def _spline_exact(c, curves, tol=1e-3, anywhere=False):
    """The control_knots parameters that draw this spline exactly as Fusion has it, or None.

    A spline is drawn as a fit spline through some of Fusion's samples, which strays from the
    real curve by up to a few tenths of a millimetre between them. Where another curve ends on
    the spline (not at its ends), it then ends beside it: the loop is open and the region is
    lost, so the extrude takes a bigger one (a jaw cut into an outline: one region of 2,378 mm2
    for Fusion's 1,971 and 408). Such a spline is drawn from its own control points and knots.
    Only a clamped spline whose control points lie in the sketch plane and that the engine can
    draw exactly (weights all 1, or degree 2) is taken, and only where a curve ends on it
    (`anywhere`: also where none does; see _sketch_region_ways).
    """
    nb = c.get("nurbs") or {}
    cps, knots, deg = nb.get("control_points") or [], nb.get("knots") or [], nb.get("degree")
    smp = [q for q in c.get("samples") or [] if q]
    if not cps or not isinstance(deg, int) or not 1 <= deg <= 9 or nb.get("periodic") \
            or len(knots) != len(cps) + deg + 1 or len(smp) < 2:
        return None
    if any(abs(k - knots[0]) > 1e-12 for k in knots[:deg + 1]) or \
            any(abs(k - knots[-1]) > 1e-12 for k in knots[-deg - 1:]) or \
            any(b < a for a, b in zip(knots, knots[1:])):
        return None
    if any(len(q) < 2 for q in cps) or not _flat(cps):
        return None
    w = nb.get("weights") or []
    rational = nb.get("rational") and w and any(abs(x - 1.0) > 1e-12 for x in w)
    if rational and (deg != 2 or len(w) != len(cps) or min(w) <= 0):
        return None
    # the control polygon ends on the curve's ends: they must be the samples' ends, the same frame
    if math.hypot(cps[0][0] - smp[0][0], cps[0][1] - smp[0][1]) > tol or \
            math.hypot(cps[-1][0] - smp[-1][0], cps[-1][1] - smp[-1][1]) > tol:
        return None

    def off(q):
        best = None
        for a, b in zip(smp, smp[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            ll = dx * dx + dy * dy
            t = 0.0 if ll == 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / ll))
            d = math.hypot(q[0] - a[0] - t * dx, q[1] - a[1] - t * dy)
            best = d if best is None or d < best else best
        return best

    ends_on = bool(anywhere)
    for o in ([] if anywhere else curves):
        if o is c or o.get("construction"):
            continue
        os_ = [q for q in (o.get("start"), o.get("end")) if q]
        if not os_ and o.get("samples"):
            os_ = [o["samples"][0], o["samples"][-1]]
        for q in os_:
            if min(math.hypot(q[0] - e[0], q[1] - e[1]) for e in (smp[0], smp[-1])) <= tol:
                continue
            if off(q) <= 0.05:      # the samples' chords stray from the curve too
                ends_on = True
                break
        if ends_on:
            break
    if not ends_on:
        return None
    prm = {"points": [[q[0], q[1]] for q in cps], "knots": list(knots), "degree": deg}
    if rational:
        prm["weights"] = list(w)
    return prm


def _fusion_regions(step, ctx):
    """Fusion's regions of this sketch that later features name (area, pick point), until a
    later sketch of the same name: those are what the rebuilt sketch must have too."""
    tl = ctx.get("timeline") or []
    name = (step.get("sketch") or {}).get("name")
    at = next((k for k, s in enumerate(tl) if s is step), None)
    if at is None or not name:
        return []
    out, seen = [], set()
    for s in tl[at + 1:]:
        if s.get("entity") == "Sketch" and (s.get("sketch") or {}).get("name") == name:
            break
        for p in s.get("profiles") or []:
            if not isinstance(p, dict) or p.get("sketch") != name or p.get("kind") == "text":
                continue
            a, c = p.get("area_mm2"), profile_point(p, ctx)
            if not a or not c:
                continue
            k = (round(a, 4), round(c[0], 4), round(c[1], 4))
            if k not in seen:
                seen.add(k)
                out.append((a, c))
    return out


def _regions_found(cli, cmds):
    """SolidCraft's regions (sketch.inspect `profiles`) of these sketch commands, or None."""
    res, err = _cli_json(cli, ["run", "--results"], list(cmds) + [{"command": "sketch.inspect", "params": {}}])
    if err or not isinstance(res, (dict, list)):
        return None
    if isinstance(res, dict):
        if isinstance(res.get("error"), dict):
            return None
        res = res.get("results")
    if not isinstance(res, list) or not res:
        return None
    last = res[-1]
    last = last.get("result", last) if isinstance(last, dict) and "result" in last else last
    profs = last.get("profiles") if isinstance(last, dict) else None
    return profs if isinstance(profs, list) else None


def _regions_score(found, wanted, count):
    """(Fusion regions found again, region count as Fusion's) for SolidCraft's regions `found`:
    the same test match_profiles makes (area within 1 %, centroid within 2 % of the size)."""
    if found is None:
        return (-1, False)
    used, hit = set(), 0
    for a, c in wanted:
        best, best_d = None, None
        for f in found:
            fa, fc = f.get("area_mm2"), f.get("centroid_sketch")
            if fa is None or not fc or f.get("index") in used:
                continue
            if abs(fa - a) > 0.01 * max(a, fa) + 1e-6:
                continue
            d = math.hypot(fc[0] - c[0], fc[1] - c[1])
            if d <= 0.02 * math.sqrt(max(a, fa)) + 1e-4 and (best_d is None or d < best_d):
                best, best_d = f.get("index"), d
        if best is not None:
            used.add(best)
            hit += 1
    return (hit, bool(count) and len(found) == count)


SKETCH_ROUND_ND = 6     # decimals (mm) a sketch is redrawn at when Fusion's noise splits its regions


def _round_sketch_cmd(cmd, nd=SKETCH_ROUND_ND):
    """A sketch curve command with its positions rounded to `nd` decimals (knots stay)."""
    def r(v):
        if isinstance(v, float):
            return round(v, nd)
        if isinstance(v, list):
            return [r(x) for x in v]
        return v
    prm = dict(cmd.get("params") or {})
    for k in ("points", "center", "start", "end", "major", "radius", "minor_radius"):
        if k in prm:
            prm[k] = r(prm[k])
    return dict(cmd, params=prm)


def _overlapping_lines(cmds, tol=1e-6):
    """Indices of the drawn lines that lie wholly on another drawn line (collinear, within it).

    Fusion keeps such lines (a side drawn once whole and again in pieces) and finds its regions
    as if the side were drawn once; the engine's regions break up there (a region lost, two
    merged). Drawn as construction lines they still carry their ids and points."""
    lines = [(i, c["params"]["points"]) for i, c in enumerate(cmds)
             if c.get("command") == "sketch.line" and not (c.get("params") or {}).get("construction")
             and len((c.get("params") or {}).get("points") or []) == 2]

    def within(p, q):
        (a, b) = q
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln < 1e-9:
            return False
        ux, uy = dx / ln, dy / ln
        for pt in p:
            if abs((pt[0] - a[0]) * uy - (pt[1] - a[1]) * ux) > tol:
                return False
            t = (pt[0] - a[0]) * ux + (pt[1] - a[1]) * uy
            if t < -tol or t > ln + tol:
                return False
        return True

    drop = set()
    for i, p in lines:
        for j, q in lines:
            # of two lines that are the same, the first one drawn stays
            if i != j and j not in drop and within(p, q) and not (within(q, p) and j > i):
                drop.add(i)
                break
    return drop


def _sketch_region_ways(step, out, first_cmd, fitted, curves, ctx):
    """Redraw a sketch whose regions are not Fusion's, where a way to draw it that is closer to
    Fusion's gives them back. -> a word for the way taken, or None.

    Two causes, both measured on the regions SolidCraft finds against those Fusion's features
    name (area and centroid) and the sketch's region count:
    - Fusion keeps curves that meet only to its own tolerance (a line that stops 3.5e-7 mm
      short of an edge, a circle 2.4e-7 mm past the corner it should touch). Fusion closes the
      region there, the engine does not: the region is lost or merged with its neighbour, and
      the profile point picks the neighbour ("two profile points pick the same profile").
      Drawn with its positions rounded to 1e-6 mm such curves meet.
    - A spline drawn as a fit spline through 33 of Fusion's samples strays from the curve by a
      few tenths of a millimetre: a thin region along it (a ring 0.1 mm wide between a spline
      loop and a rectangle) comes out several % off in area or crossed. Splines that the engine
      can draw exactly are then drawn from their control points (`_spline_exact`).
    A way is taken only if it finds more of Fusion's regions again (or as many, and the count
    Fusion has where the drawing as it is does not); the drawing as it is stays otherwise.
    """
    cli, name = ctx.get("cli"), (step.get("sketch") or {}).get("name")
    if not cli or not name:
        return None
    wanted = _fusion_regions(step, ctx)
    if not wanted:
        return None
    count = (step.get("sketch") or {}).get("profile_count")
    head, body = out[first_cmd:first_cmd + 1], out[first_cmd + 1:]
    found = _regions_found(cli, head + body)
    if found is None:           # it does not build alone: nothing to compare
        return None
    score = _regions_score(found, wanted, count)
    ctx.setdefault("target_profiles", {})[name] = found
    if score[0] == len(wanted) and (score[1] or not count):
        return None
    exact = {}
    for k, c in fitted:
        prm = _spline_exact(c, curves, anywhere=True)
        if prm:
            exact[k - first_cmd - 1] = {"command": "sketch.spline.control_knots",
                                        "params": dict(prm, construction=bool(c.get("construction")))}
    overlaps = _overlapping_lines(body)

    def drawn(fixes):
        cmds = []
        for k, c in enumerate(body):
            if "exact splines" in fixes and k in exact:
                c = exact[k]
            if "overlaps" in fixes and k in overlaps:
                c = dict(c, params=dict(c["params"], construction=True))
            if "rounded" in fixes and str(c.get("command", "")).startswith("sketch."):
                c = _round_sketch_cmd(c)
            cmds.append(c)
        return cmds
    fixes = ["rounded"] + (["exact splines"] if exact else []) + (["overlaps"] if overlaps else [])
    ways = [(", ".join(w), drawn(w)) for n in range(1, len(fixes) + 1)
            for w in itertools.combinations(fixes, n)]
    best = None
    for word, cmds in ways:
        if cmds == body:
            continue
        got = _regions_found(cli, head + cmds)
        sc = _regions_score(got, wanted, count)
        if sc[0] >= score[0] and sc[1] >= score[1] and sc != score and \
                (best is None or sc > best[0]):
            best = (sc, word, cmds, got)
    if best is None:
        return None
    out[first_cmd + 1:] = best[2]
    ctx["sketch_cmds"][name] = list(out[first_cmd:])
    ctx["target_profiles"][name] = best[3]
    return best[1]


def _sketch_maybe_unread(step, ctx):
    """Is a sketch that reads empty perhaps not empty? A mesh section sketch (made by the
    MeshPlanarSection step before it) holds curves the extractor does not read: one such sketch
    reads empty and a later loft takes a 9350 mm2 region of it. Any later step that names the
    sketch says the same."""
    tl = ctx.get("timeline") or []
    pos = next((k for k, s in enumerate(tl) if s.get("index") == step.get("index")), None)
    if pos is None:
        return True
    if pos and str(tl[pos - 1].get("name") or "").startswith("MeshPlanarSection"):
        return True
    name = (step.get("sketch") or {}).get("name")
    later = [s for s in tl[pos + 1:] if s.get("entity") != "Sketch"]
    return any('"sketch": {}'.format(json.dumps(name)) in json.dumps(s) for s in later)


def emit_sketch(step, out, ctx):
    sk = step.get("sketch") or {}
    this_step = step      # `step` is reused below for the spacing of a spline's samples
    plane = (sk.get("plane") or {}).get("name")
    # An empty sketch: no curve, no text, no region, no point but its origin. It changes
    # nothing in the model; it is drawn as the empty sketch it is, or carried where its plane
    # was not recorded.
    empty = (not sk.get("curves") and not sk.get("texts") and not sk.get("profile_count")
             and all(list(p.get("at") or [])[:2] == [0.0, 0.0] for p in sk.get("points") or [])
             and not _sketch_maybe_unread(step, ctx))
    if plane in ORIGIN_PLANES:
        spec = plane
    else:
        spec = plane_frame(sk)
        if spec is None and empty:
            return {"carried": True, "empty_sketch": True}
        if spec is None:
            raise Skip(
                "sketch is on {} and carries no usable coordinate frame".format(
                    plane or "an unnamed plane"))

    first_cmd = len(out)
    ctx.setdefault("sketch_recs", {})[sk.get("name")] = sk
    ctx.setdefault("plane_specs", {})[sk.get("name")] = spec
    out.append({"command": "sketch.create", "params": {"plane": spec}})
    # The engine names sketches Sketch1, Sketch2, ... in the order they are created. Features
    # name their sketch, because the last one drawn is not always the one they use.
    ctx.setdefault("sc_sketch", {})[sk.get("name")] = "Sketch{}".format(
        sum(1 for c in out if c["command"] == "sketch.create"))

    curves = sk.get("curves") or []
    if not curves:
        if sk.get("texts"):
            # A sketch that holds only text: nothing to draw now, the text is drawn as its
            # outline when a feature uses it.
            del out[first_cmd:]
            ctx["sc_sketch"].pop(sk.get("name"), None)
            ctx["sketches"].add(sk.get("name"))
            return {"curves_made": 0, "texts": len(sk["texts"])}
        if empty:
            ctx["sketches"].add(sk.get("name"))
            ctx.setdefault("sketch_cmds", {})[sk.get("name")] = list(out[first_cmd:])
            ctx.setdefault("frames", {})[sk.get("name")] = (
                spec if isinstance(spec, dict) else PLANE_FRAMES.get(spec))
            return {"curves_made": 0, "empty_sketch": True}
        raise Skip("sketch has no readable curves")

    made = 0
    exact_splines = 0
    fitted = []       # (index in out, curve) of the splines drawn through samples
    flattened = 0
    unsupported = {}
    # SolidCraft names sketch curves predictably and per type -- l1, l2 for lines, c1 for
    # circles, a1 for arcs -- and addresses their points as "l1.start", "c1.center". Counting
    # as we emit therefore tells us the id of every curve without having to read anything back,
    # which is what lets a constraint be written in the same script that creates its operands.
    seq = {"line": 0, "circle": 0, "arc": 0}
    prefix = {"line": "l", "circle": "c", "arc": "a"}
    ids = {}  # Fusion entity token -> SolidCraft curve id
    spline_ids, splines = {}, 0   # the same for splines (s1, s2, both kinds of them): for paths only
    point_ids = {}  # Fusion point token -> SolidCraft point id ("l1.start", "c1.center")
    at = {}   # SolidCraft point id -> where it was drawn
    zero_lines = 0

    for c in curves:
        kind = c.get("type")
        cons = bool(c.get("construction"))
        try:
            if kind == "line" and c.get("start") and c.get("end") and math.hypot(
                    c["end"][0] - c["start"][0], c["end"][1] - c["start"][1]) < ZERO_LINE_MM:
                # A line whose ends lie together (Fusion keeps such leftovers; the engine refuses
                # them, and then the whole sketch with them). It bounds no region: leave it out.
                zero_lines += 1
                continue
            if kind == "line" and c.get("start") and c.get("end"):
                out.append({"command": "sketch.line",
                            "params": {"points": [c["start"], c["end"]], "construction": cons}})
            elif kind == "circle" and c.get("center") and c.get("radius_mm") is not None:
                out.append({"command": "sketch.circle.center",
                            "params": {"center": c["center"], "radius": c["radius_mm"],
                                       "construction": cons}})
            elif kind == "arc" and c.get("center") and c.get("start") and c.get("end"):
                out.append({"command": "sketch.arc.center_point",
                            "params": {"center": c["center"], "start": c["start"],
                                       "end": c["end"], "construction": cons}})
            elif kind in ("fitted_spline", "fixed_spline", "control_spline", "conic") and \
                    c.get("samples") and _spline_exact(c, curves):
                out.append({"command": "sketch.spline.control_knots",
                            "params": dict(_spline_exact(c, curves), construction=cons)})
                exact_splines += 1
            elif kind in ("fitted_spline", "fixed_spline", "control_spline", "conic") and \
                    c.get("samples"):
                # Crosslink 2026-11-15 (schema 18): points Fusion measured along the curve. A
                # fit spline through them follows the real shape closely; the original's own
                # control points would need knots and weights the target's spline does not take.
                pts = [q for q in c["samples"] if q]
                # 400 fit points per spline made the engine take minutes per build on logo
                # sketches; 33 evenly spread ones keep the shape (ends always included).
                if len(pts) > SPLINE_POINTS:
                    step = (len(pts) - 1) / float(SPLINE_POINTS - 1)
                    pts = [pts[int(round(k * step))] for k in range(SPLINE_POINTS)]
                if any(len(q) != 2 for q in pts) and _flat(pts):
                    pts = [[q[0], q[1]] for q in pts]
                    flattened += 1
                if any(len(q) != 2 for q in pts):
                    raise ValueError("spline leaves the sketch plane")
                prm = {"points": pts, "construction": cons}
                if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0],
                                               pts[0][1] - pts[-1][1]) < 1e-7:
                    prm = {"points": pts[:-1], "periodic": True, "construction": cons}
                out.append({"command": "sketch.spline.fit_point", "params": prm})
                fitted.append((len(out) - 1, c))
            elif kind == "fitted_spline" and c.get("points"):
                pts = [p for p in c["points"] if p]
                if len(pts) < 2:
                    raise ValueError("too few points")
                out.append({"command": "sketch.spline.fit_point",
                            "params": {"points": pts, "construction": cons}})
            elif kind == "ellipse" and c.get("center") and c.get("major_end") and \
                    c.get("minor_radius_mm") and not c.get("orientation_unrecorded") and \
                    not c.get("axis_labels_suspect"):
                out.append({"command": "sketch.ellipse",
                            "params": {"center": c["center"], "major": c["major_end"],
                                       "minor_radius": c["minor_radius_mm"], "axes": False,
                                       "construction": cons}})
            elif kind == "ellipse":
                raise ValueError("ellipse needs major/minor axes that were not captured")
            else:
                raise ValueError("no mapping")
            made += 1
            if out[-1]["command"].startswith("sketch.spline."):
                splines += 1
                if c.get("token"):
                    spline_ids[c["token"]] = "s{}".format(splines)
            if kind in seq:
                seq[kind] += 1
                cid = "{}{}".format(prefix[kind], seq[kind])
                tok = c.get("token")
                if tok:
                    ids[tok] = cid
                for role, ptok in (c.get("point_tokens") or {}).items():
                    if role in ("start", "end", "center") and c.get(role) and ptok:
                        # a point shared by two curves keeps the id of the first one drawn
                        point_ids.setdefault(ptok, "{}.{}".format(cid, role))
                        at.setdefault("{}.{}".format(cid, role), c[role])
        except Exception as e:
            unsupported[kind] = unsupported.get(kind, 0) + 1
            del e

    if not made:
        raise Skip("no curve in this sketch could be translated ({})".format(
            ", ".join("{}x{}".format(v, k) for k, v in unsupported.items()) or "empty"))

    ctx["sketches"].add(sk.get("name"))
    # the frame the profiles were recorded in: a sketch of a placed component keeps its own
    ctx.setdefault("fusion_frames", {})[sk.get("name")] = plane_frame(
        dict(sk, transform=sk["transform_local"]) if sk.get("transform_local") else sk)
    ctx.setdefault("curve_bounds", {})[sk.get("name")] = curve_bounds(curves)
    # Fusion curve token -> the engine's curve id, for a feature that names curves (a pipe's path)
    ctx.setdefault("curve_ids", {})[sk.get("name")] = dict(ids, **spline_ids)
    ctx.setdefault("sketch_cmds", {})[sk.get("name")] = list(out[first_cmd:])
    # Sketch names repeat across components (every component has its Sketch1): the regions
    # found for an earlier sketch of the same name are not this one's.
    ctx.setdefault("target_profiles", {}).pop(sk.get("name"), None)
    ctx.setdefault("frames", {})[sk.get("name")] = (
        spec if isinstance(spec, dict) else PLANE_FRAMES.get(spec))
    regions_way = _sketch_region_ways(this_step, out, first_cmd, fitted, curves, ctx)

    extra = {}
    if ctx.get("constraints"):
        # Fusion's sketch origin: a sketch point at (0, 0) that ends no curve. SolidCraft's is
        # "origin", and a curve drawn through (0, 0) is joined to it already.
        ends = {t for c in curves for t in (c.get("point_tokens") or {}).values()}
        for p in sk.get("points") or []:
            if p.get("token") and p.get("token") not in ends and \
                    list(p.get("at") or [])[:2] == [0.0, 0.0]:
                point_ids.setdefault(p["token"], "origin")
                at["origin"] = [0.0, 0.0]
                break
        rel = []
        try:
            made_rel = emit_sketch_relations(sk, ids, out, pts=point_ids, at=at, rel=rel,
                                             reserved=ctx.get("reserved_dims") or set())
            refused = []
            why = relations_hold(ctx, out[first_cmd:], rel, refused) if rel else None
            regions = [r for r in refused if r.endswith("change the sketch's regions")]
            refused = [r for r in refused if r not in regions]
            if refused and not why:
                made_rel = dict(made_rel, relations_refused=len(refused),
                                relations_refused_first=refused[0])
            if regions and not why:
                made_rel = dict(made_rel, relations_regions=regions[0])
        except Exception as e:
            # the relations are an extra: a fault in them must not cost the sketch itself
            made_rel, why = {}, "{}: {}".format(type(e).__name__, e)[:200]
        if why:
            made_rel = {"relations_dropped": why}
        elif rel:
            out.extend(rel)
            # remembered so a later step that does not match can be tried without them
            ctx.setdefault("rel_spans", []).append({"sketch": sk.get("name"), "cmds": rel})
        extra = made_rel
    if exact_splines:
        extra = dict(extra, splines_exact=exact_splines)
    if regions_way:
        extra = dict(extra, regions_redrawn=regions_way)
    if flattened:
        extra = dict(extra, splines_flattened=flattened)
    if zero_lines:
        extra = dict(extra, zero_length_lines_left_out=zero_lines)
    return dict({"curves_made": made}, **extra) if not unsupported else \
        dict({"curves_made": made, "curves_skipped": unsupported}, **extra)

    return {"curves_made": made, "curves_skipped": unsupported} if unsupported else {"curves_made": made}



# A sketch line shorter than this is refused by the engine as zero-length (6e-7 mm is, 1e-6 mm
# is not); its ends are one point to the engine anyway.
ZERO_LINE_MM = 1e-6

# Fusion constraint name -> SolidCraft command, for the ones that take two operands the same way.
CONSTRAINT_CMDS = {
    "parallel": "sketch.constraint.parallel",
    "perpendicular": "sketch.constraint.perpendicular",
    "collinear": "sketch.constraint.collinear",
    "concentric": "sketch.constraint.concentric",
    "equal": "sketch.constraint.equal",
    "tangent": "sketch.constraint.tangent",
    "symmetry": "sketch.constraint.symmetry",
    "midpoint": "sketch.constraint.midpoint",
}

# Dimension class name -> the kind of dimension to place.
DIMENSION_KINDS = {
    "linear": "distance", "offset": "distance", "lineardiameter": "diameter",
    "radial": "radius", "diameter": "diameter", "angular": "angle",
    "distancebetweenlines": "distance", "distancebetweenpointandline": "distance",
}


def emit_sketch_relations(sk, ids, out, pts=None, at=None, rel=None, reserved=()):
    """Re-apply Fusion's constraints and dimensions to the curves just created.

    Without these the geometry lands in the right place but holds no relationships, so changing a
    parameter moves nothing in the sketch. With them, a dimension driven by "width" still drives
    the part.

    ids maps Fusion's curve tokens to SolidCraft's curve ids, pts its point tokens to point ids
    ("l1.start", "origin") and at those point ids to where they were drawn. Commands go to rel
    (or to out when rel is not given). A dimension whose Fusion name is in `reserved` uses that
    parameter, so a change of "d1" reaches it as it does in Fusion.

    Coincidence of two points drawn at the same place is left to the curve commands, which join
    them already; re-stating it would only over-constrain the sketch.
    """
    pts, at = pts or {}, at or {}
    dest = out if rel is None else rel
    made = {"constraints": 0, "dimensions": 0, "skipped": 0}

    def ref(t):
        return ids.get(t) or pts.get(t)

    def is_point(r):
        return r == "origin" or "." in (r or "")

    for k in sk.get("constraints") or []:
        kind = (k.get("type") or "").lower()
        refs = [ref(t) for t in (k.get("refs") or [])]
        if not refs or any(r is None for r in refs):
            made["skipped"] += 1
            continue
        cmd = None
        if kind in ("horizontal", "vertical") and len(refs) == 1 and not is_point(refs[0]):
            cmd, params = "sketch.constraint." + kind, {"line": refs[0]}
        elif kind in ("horizontalpoints", "verticalpoints") and len(refs) == 2 \
                and all(is_point(r) for r in refs):
            cmd, params = "sketch.constraint." + kind[:-6], {"points": refs}
        elif kind == "coincident" and len(refs) == 2:
            a, b = refs
            if is_point(a) and is_point(b):
                pa, pb = at.get(a), at.get(b)
                if pa and pb and math.hypot(pa[0] - pb[0], pa[1] - pb[1]) < 1e-9:
                    continue    # drawn at the same place: joined already
                cmd, params = "sketch.constraint.coincident", {"a": a, "b": b}
            else:
                # SolidCraft takes the point first; two lines would become collinear instead
                if not (is_point(a) or is_point(b)):
                    made["skipped"] += 1
                    continue
                p, c = (a, b) if is_point(a) else (b, a)
                cmd, params = "sketch.constraint.coincident", {"a": p, "b": c}
        elif kind == "midpoint" and len(refs) == 2:
            p, c = (refs[0], refs[1]) if is_point(refs[0]) else (refs[1], refs[0])
            if not is_point(p) or is_point(c):
                made["skipped"] += 1
                continue
            cmd, params = "sketch.constraint.midpoint", {"point": p, "line": c}
        elif kind == "symmetry" and len(refs) == 3:
            cmd, params = "sketch.constraint.symmetry", {"a": refs[0], "b": refs[1], "line": refs[2]}
        elif kind in CONSTRAINT_CMDS and kind != "symmetry" and len(refs) == 2:
            if kind != "concentric" and any(is_point(r) for r in refs):
                made["skipped"] += 1
                continue
            cmd, params = CONSTRAINT_CMDS[kind], {"a": refs[0], "b": refs[1]}
        if not cmd:
            made["skipped"] += 1
            continue
        dest.append({"command": cmd, "params": params})
        made["constraints"] += 1

    for d in sk.get("dimensions") or []:
        kind = DIMENSION_KINDS.get((d.get("type") or "").lower())
        refs = [ref(t) for t in (d.get("refs") or [])]
        value = d.get("expression")
        if not kind or not refs or any(r is None for r in refs) or not value:
            made["skipped"] += 1
            continue
        if kind == "distance" and len(refs) == 1 and not is_point(refs[0]):
            kind = "length"
        elif kind == "distance" and len(refs) == 2 and all(
                r.startswith("l") and not is_point(r) for r in refs):
            # Between two lines SolidCraft measures the angle, and a distance only while they are
            # parallel: a parameter that tilts one turns it into an angle and the script fails.
            # Fusion's distance between parallel lines is that of a point of one to the other.
            refs = [refs[0] + ".start", refs[1]]
        elif kind == "distance" and len(refs) == 2 and all(is_point(r) for r in refs):
            # Fusion's linear dimension measures along x, along y or point to point; the record
            # does not say which, the drawn points and the value do.
            pa, pb = at.get(refs[0]), at.get(refs[1])
            v = d.get("value_mm")
            if not pa or not pb or v is None:
                made["skipped"] += 1
                continue
            dx, dy = abs(pb[0] - pa[0]), abs(pb[1] - pa[1])
            tol = 1e-6 * max(1.0, abs(v))
            if dy > tol and abs(dx - v) <= tol:
                kind = "horizontal"
            elif dx > tol and abs(dy - v) <= tol:
                kind = "vertical"
            elif abs(math.hypot(dx, dy) - v) <= tol:
                kind = "distance"
            else:
                made["skipped"] += 1
                continue
        if (d.get("name") or "") in reserved:
            value = d["name"]
        dest.append({"command": "sketch.dimension",
                     "params": {"entities": refs[:2], "type": kind, "value": value}})
        made["dimensions"] += 1

    return {"relations": made} if (made["constraints"] or made["dimensions"]) else {}


RELATIONS_REFUSED_MAX = 8
RELATIONS_RETRY_SINGLE = 3   # nearest earlier sketches tried, together and then one by one
RELATIONS_RETRY_REACH = 80   # only sketches this few commands back: an earlier one means a replay
RELATIONS_RETRY_BUDGET = 8   # tries per design (each is one more build of the step, often a replay)


def _picks_faces(cmds):
    """True when a command picks a face or an edge by a point, or a sketch's profiles by their
    numbers: what a sketch's relations can change (a dimension can change which of two
    coplanar faces a point resolves to, and the solved sketch can number its profiles in
    another order: one design's first extrude took the wrong profiles and came out 5 % short)."""
    for c in cmds:
        p = c.get("params") or {}
        if p.get("faces") or p.get("edges") or p.get("profiles") is not None \
                or isinstance(p.get("plane"), dict) and "face" in p["plane"]:
            return True
    return False


def _strip_relations(cmds, spans, upto):
    """-> (commands without the relation commands of `spans` among the first `upto`, sorted
    positions taken out). A sketch's relations move none of its curves (relations_hold saw to
    that), so the bodies stay; only how the engine names their faces may change."""
    drop = {id(c) for s in spans for c in s["cmds"]}
    pos = [i for i, c in enumerate(cmds[:upto]) if id(c) in drop]
    gone = set(pos)
    return [c for i, c in enumerate(cmds) if i not in gone], pos


def relations_hold(ctx, sketch_cmds, rel, refused=None):
    """Build the sketch alone with its relations and see that nothing moved.

    The relations are Fusion's own and the curves are where Fusion's solver left them, so a
    right translation of them moves nothing. A wrong one (a dimension read along the wrong axis,
    a constraint on the wrong curve) moves curves; then the sketch is drawn as before, without
    them. One that SolidCraft refuses by itself (a dimension its solver counts as already
    determined by others, where Fusion's did not) is left out of `rel` and the rest tried again,
    up to RELATIONS_REFUSED_MAX times; `refused` gets the reasons.
    -> None when they hold, else why not."""
    cli = ctx.get("cli")
    if not cli:
        return "no SolidCraft to check them with"
    head = list(ctx.get("param_cmds") or []) + list(sketch_cmds)
    while True:
        script = head + list(rel) + [{"command": "sketch.inspect", "params": {}}]
        res, err = _cli_json(cli, ["run", "--results"], script)
        if isinstance(res, dict) and isinstance(res.get("error"), dict):
            e = res["error"]
            k = (e.get("step") or 0) - 1 - len(head)  # "step" counts from 1
            if not (0 <= k < len(rel)) or (refused is not None and len(refused) >= RELATIONS_REFUSED_MAX):
                return "{}: {}".format(e.get("command"), e.get("error"))[:200]
            if refused is not None:
                refused.append("{}: {}".format(e.get("command"), e.get("error"))[:200])
            del rel[k]
            if not rel:
                return "every relation was refused"
            continue
        if isinstance(res, dict) and isinstance(res.get("results"), list):
            res = res["results"]
        break
    if err or not isinstance(res, list) or not res or not isinstance(res[-1], dict):
        return (err or "no answer")[:200]
    got = {c.get("id"): c for c in res[-1].get("curves") or []}
    if res[-1].get("failing"):
        return "the solver reports failing constraints"
    seq = {"l": 0, "c": 0, "a": 0}
    for c in sketch_cmds:
        cmd, p = c["command"], c["params"]
        kind = {"sketch.line": "l", "sketch.circle.center": "c", "sketch.arc.center_point": "a"}.get(cmd)
        if not kind:
            continue
        seq[kind] += 1
        g = got.get("{}{}".format(kind, seq[kind]))
        if g is None:
            return "curve {}{} is missing after the relations".format(kind, seq[kind])
        if kind == "l":
            want = [("start_at", p["points"][0]), ("end_at", p["points"][1])]
        elif kind == "c":
            want = [("center_at", p.get("center"))]
        else:
            want = [("center_at", p.get("center")), ("start_at", p.get("start")),
                    ("end_at", p.get("end"))]
        for key, w in want:
            v = g.get(key)
            if not v or not w or math.hypot(v[0] - w[0], v[1] - w[1]) > 1e-6 * max(1.0, abs(w[0]), abs(w[1])):
                return "{}{} moved: {} {} instead of {}".format(kind, seq[kind], key, v, w)
        if kind == "c" and abs((g.get("radius") or 0) - (p.get("radius") or 0)) > 1e-6 * max(1.0, p.get("radius") or 0):
            return "c{} changed its radius".format(seq[kind])
    # 16 Dec: the curves can stay where they are and the regions still change: SolidCraft
    # finds the profiles from how the curves are tied together, and one design's first sketch
    # had 23 regions without its relations and 22 with them (two merged), so the extrude took
    # the wrong ones and came out 5 % short. The regions must be the ones the curves alone make;
    # where they are not, the kind of relation that changes them is left out, else all of them.
    plain = _regions(cli, list(sketch_cmds))
    if plain is not None and not _same_regions(_regions_of(res[-1]), plain):
        kinds = []
        for c in rel:
            k = c.get("command")
            if k not in kinds:
                kinds.append(k)
        best = None
        for k in kinds:
            rest = [c for c in rel if c.get("command") != k]
            if rest and _same_regions(_regions(cli, head + rest), plain) and \
                    (best is None or len(rest) > len(best[1])):
                best = (k, rest)
        if best is None:
            return "the relations change the sketch's regions"
        n = len(rel) - len(best[1])
        rel[:] = best[1]
        if refused is not None:
            refused.append("{} x{} left out: they change the sketch's regions".format(best[0], n))
    return None


def _regions_of(inspect):
    """The regions of a sketch.inspect answer, as sorted areas (to 1e-6 mm2), or None."""
    profs = (inspect or {}).get("profiles") if isinstance(inspect, dict) else None
    if profs is None:
        return None
    return sorted(q.get("area_mm2") or 0.0 for q in profs)


def _same_regions(a, b):
    """True when two region lists (see _regions_of) have as many regions of the same areas."""
    if a is None or b is None or len(a) != len(b):
        return False
    return all(abs(x - y) <= 1e-6 * max(1.0, abs(x), abs(y)) for x, y in zip(a, b))


def _regions(cli, cmds):
    """The regions SolidCraft finds in these sketch commands (see _regions_of), or None."""
    res, err = _cli_json(cli, ["run", "--results"], list(cmds) + [{"command": "sketch.inspect", "params": {}}])
    if err or not isinstance(res, (dict, list)):
        return None
    if isinstance(res, dict):
        if isinstance(res.get("error"), dict):
            return None
        res = res.get("results")
    if not isinstance(res, list) or not res:
        return None
    last = res[-1]
    return _regions_of(last.get("result", last) if isinstance(last, dict) and "result" in last else last)


# ---------------------------------------------------------------------------
# features
# ---------------------------------------------------------------------------

def curve_bounds(curves):
    """2D extent of a sketch's curves in sketch coordinates (mm), or None."""
    xs, ys = [], []
    for c in curves:
        r = c.get("radius_mm") or 0.0
        ctr = c.get("center")
        if ctr and c.get("type") in ("circle", "arc"):
            if not r and c.get("start"):
                r = math.hypot(c["start"][0] - ctr[0], c["start"][1] - ctr[1])
            xs += [ctr[0] - r, ctr[0] + r]
            ys += [ctr[1] - r, ctr[1] + r]
        for k in ("start", "end"):
            if c.get(k):
                xs.append(c[k][0]); ys.append(c[k][1])
        for q in c.get("points") or []:
            if q:
                xs.append(q[0]); ys.append(q[1])
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def profile_point(prof, ctx):
    """The 2D pick point of a profile, in its sketch's coordinates.

    Crosslink 2026-11-15. The extractor's `point` is `modelToSketchSpace(centroid)`, but Fusion
    returns a profile's centroid and bounding box in SKETCH space for most sketches (1,624 of
    1,740 profiles on rotated sketches across the hub have z == 0 there), so the conversion is
    applied to a point that is already local and lands somewhere else: every sketch off XY gave
    "unknown profile". The raw `centroid_model` is kept in the timeline, so the right point can
    be recovered here without going back to Fusion: test both readings against where the
    sketch's curves actually are and take the one that fits.
    """
    pt = prof.get("point")
    c = prof.get("centroid_model")
    if not c or len(c) < 3:
        return pt
    name = prof.get("sketch")
    frame = (ctx.get("fusion_frames") or {}).get(name)
    bounds = (ctx.get("curve_bounds") or {}).get(name)
    bb = prof.get("bbox_model") or [c, c]

    def inside(q, tol):
        return bounds is None or (bounds[0] - tol <= q[0] <= bounds[2] + tol
                                  and bounds[1] - tol <= q[1] <= bounds[3] + tol)

    tol = 1e-3 + (0.01 * max(bounds[2] - bounds[0], bounds[3] - bounds[1]) if bounds else 0.0)

    # reading A: the values are already sketch coordinates
    a_ok = all(abs(q[2]) < 1e-6 for q in [c] + list(bb)) and inside(c, tol)
    a_pt = [round(c[0], 9), round(c[1], 9)]

    # reading B: the values are model coordinates and must be projected onto the sketch plane
    b_ok, b_pt = False, None
    if frame:
        o, x, y = frame["origin"], frame["x_dir"], frame["y_dir"]
        n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]

        def local(q):
            d = [q[i] - o[i] for i in range(3)]
            return (sum(d[i] * x[i] for i in range(3)), sum(d[i] * y[i] for i in range(3)),
                    sum(d[i] * n[i] for i in range(3)))
        lc = local(c)
        b_pt = [round(lc[0], 9), round(lc[1], 9)]
        b_ok = all(abs(local(q)[2]) < 1e-4 for q in [c] + list(bb)) and inside(lc, tol)

    if a_ok and not b_ok:
        return a_pt
    if b_ok and not a_ok:
        return b_pt
    if a_ok and b_ok:
        return a_pt
    # reading A on a sketch whose curves Fusion keeps a little off its plane, all at one height
    # (see _flat): the profile lies at that height too, and the converted `point` is elsewhere
    if c[2] and _flat([c] + list(bb)) and all(inside(q, tol) for q in [c] + list(bb)):
        return a_pt
    return pt or a_pt


def target_profiles(name, ctx):
    """The profiles SolidCraft itself finds in a translated sketch (index, area, centroid).

    Crosslink 2026-11-15. Builds the sketch on its own with the CLI and asks `sketch.inspect`.
    Cached per sketch; None when no CLI is at hand or the sketch does not build alone.
    """
    cache = ctx.setdefault("target_profiles", {})
    if name in cache:
        return cache[name]
    cache[name] = None
    cli, cmds = ctx.get("cli"), (ctx.get("sketch_cmds") or {}).get(name)
    if not cli or not cmds:
        return None
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds + [{"command": "sketch.inspect", "params": {}}]}, fh)
        p = cli_run([cli, "run", tmp, "--results"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=120, cwd=os.path.dirname(cli) or None)
        res = json.loads(p.stdout)
        res = res.get("results", res) if isinstance(res, dict) else res
        last = res[-1]
        last = last.get("result", last) if isinstance(last, dict) else last
        cache[name] = last.get("profiles")
    except Exception:
        cache[name] = None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return cache[name]


def match_profiles(profs, ctx):
    """Indices of the SolidCraft profiles that are the same regions as these Fusion profiles.

    A centroid is not a pick: for an L, a ring or a crescent it lies outside its own region, and
    two nested regions can share one. Area plus centroid identifies the region itself, so the
    feature can name it by index (SolidCraft then stores it by its curves). Returns None unless
    every profile finds its own region: the engine does not take indices and points mixed.
    """
    used, out = set(), []
    # A region far too small to count (a sliver 0.0005 mm wide between two lines Fusion kept
    # apart) that the engine does not find is left out: its share of the feature is below what
    # the check after the step can see, and the step is still measured against Fusion.
    total = sum(p.get("area_mm2") or 0.0 for p in profs)
    for prof in profs:
        found = target_profiles(prof.get("sketch"), ctx)
        area, c = prof.get("area_mm2"), profile_point(prof, ctx)
        if not found or not area or not c:
            return None
        best, best_d = None, None
        for f in found:
            fa, fc = f.get("area_mm2"), f.get("centroid_sketch")
            if fa is None or not fc or (prof.get("sketch"), f.get("index")) in used:
                continue
            if abs(fa - area) > 0.01 * max(area, fa) + 1e-6:
                continue
            d = math.hypot(fc[0] - c[0], fc[1] - c[1])
            if d <= 0.02 * math.sqrt(max(area, fa)) + 1e-4 and (best_d is None or d < best_d):
                best, best_d = f.get("index"), d
        if best is None and area < SLIVER_SHARE * total and len(profs) > 1:
            continue
        if best is None:
            return None
        used.add((prof.get("sketch"), best))
        out.append(best)
    return out or None


SLIVER_SHARE = 1e-4     # a profile below this share of its feature's area may be left out


def _all_regions(profs, ctx):
    """True when these Fusion profiles together are every region SolidCraft finds in their
    sketch, though not region by region: the same total area (to 0.1 %) and the same centroid.

    Fusion splits a sketch as it was when the feature took its profiles; curves the sketch has
    besides (a circle and slot lines drawn across a disc that Fusion extruded in 4 sectors)
    split it further in the rebuild, and no single region is Fusion's. The feature then takes
    every region, which is the same shape."""
    found = target_profiles(profs[0].get("sketch"), ctx) if profs else None
    if not found:
        return False
    pts = [(p.get("area_mm2"), profile_point(p, ctx)) for p in profs]
    if any(not a or not c for a, c in pts):
        return False
    fa = [(f.get("area_mm2"), f.get("centroid_sketch")) for f in found]
    if any(a is None or not c for a, c in fa):
        return False

    def whole(items):
        tot = sum(a for a, _ in items)
        return tot, [sum(a * c[k] for a, c in items) / tot for k in (0, 1)]
    a1, c1 = whole(pts)
    a2, c2 = whole(fa)
    return abs(a1 - a2) <= 1e-3 * max(a1, a2) and \
        math.hypot(c1[0] - c2[0], c1[1] - c2[1]) <= 0.02 * math.sqrt(max(a1, a2)) + 1e-4


def profiles_param(step, ctx):
    """Re-find each profile by a point inside it, which survives parameter changes.

    If the profile's own sketch was not translated, the feature cannot be built either: emitting
    it anyway produces a script that fails halfway, which is worse than one that stops short and
    says why.
    """
    profs = step.get("profiles")
    # Crosslink 2026-11-15: a text (or anything else the extractor could not read) used as a
    # profile used to fall through to "all", which extruded the sketch's other regions instead:
    # the family sign came out as a second plate, 78 % too much volume.
    if profs and all(p.get("kind") == "text" for p in profs):
        if len(profs) != 1:
            raise Skip("several sketch texts in one feature")
        text_outline(profs[0], step, ctx, ctx["out"])
        # No profile list at all: the engine then takes every outline and treats a loop inside
        # another as its hole, which is what keeps the insides of a, e and o open. Naming
        # "all" fills them (the family sign came out 2.6 % too heavy).
        return None
    if step.get("profiles_unmapped"):
        raise Skip("a profile of this feature could not be read in Fusion")
    if not profs:
        return "all"
    wanted = {p.get("sketch") for p in profs if p.get("sketch")}
    missing = {w for w in wanted if w and w not in ctx["sketches"]}
    if missing:
        raise Skip("needs sketch {}, which was not translated".format(
            ", ".join(sorted(missing))))
    if len(wanted) == 1:
        ctx["use_sketch"] = (ctx.get("sc_sketch") or {}).get(next(iter(wanted)))
        idx = match_profiles(profs, ctx)
        if idx:
            return idx
        if _all_regions(profs, ctx):
            return "all"
    pts = [{"point": q} for q in (profile_point(p, ctx) for p in profs) if q]
    return pts or "all"


def emit_extrude(step, out, ctx):
    """One extrude per kind of profile: Fusion takes regions and texts in one feature, here
    each text is drawn as its own outline sketch and extruded with the same settings."""
    profs = step.get("profiles") or []
    texts = [p for p in profs if p.get("kind") == "text"]
    rest = [p for p in profs if p.get("kind") != "text"]
    faces = _unmapped_faces(step)
    if faces and rest and not texts and str(step.get("operation")) in ("0", "1"):
        return _emit_extrude_with_faces(step, faces, out, ctx)
    if not texts or (len(texts) == 1 and not rest):
        return _emit_extrude_one(step, out, ctx)
    detail = {}
    if rest:
        detail = _emit_extrude_one(dict(step, profiles=rest), out, ctx) or {}
        # its other ways stand for that one command, not for the texts after it
        detail = {k: v for k, v in detail.items() if k not in ("fallbacks", "extent_ways")}
    for t in texts:
        one = dict(step, profiles=[t])
        if rest and str(step.get("operation")) in ("3", "4"):
            one["operation"] = "3"
        _emit_extrude_one(one, out, ctx)
    return dict(detail, texts=len(texts))


def _unmapped_faces(step):
    """The faces of bodies among a feature's profiles that the extractor could not read as
    sketch profiles (`profiles_unmapped`: a BRepFace has no parent sketch), as profile_faces
    records; None unless every unread profile is such a face with a point on it."""
    un = step.get("profiles_unmapped") or []
    if not un or any(not isinstance(u, dict) or u.get("type") != "BRepFace"
                     or not u.get("point_on_face") or not u.get("body") for u in un):
        return None
    return [{"point": u["point_on_face"], "body": u["body"], "area_mm2": u.get("area_mm2")}
            for u in un]


def _emit_extrude_with_faces(step, faces, out, ctx):
    """An extrude (join or cut) of sketch profiles and faces of bodies together. Fusion takes
    both in one feature; the extractor reads the faces apart (they have no sketch), and the step
    stayed frozen as "a profile of this feature could not be read". Built here as the extrude of
    the profiles, then the extrude of the faces with the same extent and operation. Fusion runs
    the feature one way for all its profiles; SolidCraft takes a face's own side, so the faces'
    extrude is tried the other way too, and the profiles alone last. The step check tells
    which matches."""
    start = len(out)
    _emit_extrude_one(dict(step, profiles=None, profiles_unmapped=None, profile_faces=faces,
                           profile_count=len(faces)), out, ctx)
    face_cmds = out[start:]
    at = len(out)
    _emit_extrude_one(dict(step, profiles_unmapped=None, profile_faces=None), out, ctx)
    rest = out[at:]
    other = [dict(c, params=dict(c["params"], direction="negative"))
             if c.get("command") == "solid.extrude" and "direction" not in c.get("params", {})
             else c for c in face_cmds]
    # last, the profiles alone: a face that is the same region as profiles of the feature (a
    # sketch extruded again over the face it made) adds nothing, and its point may not find it
    chain = ([other + rest] if other != face_cmds else []) + [rest]
    return {"faces_with_profiles": len(faces), "fallbacks": chain}


def _emit_extrude_one(step, out, ctx):
    d = expr(step.get("distance"))
    to = step.get("to_point")
    through = step.get("extent_definition") == "ThroughAllExtentDefinition"
    if not d and not to and not through:
        raise Skip("no distance expression and no target ({})".format(
            step.get("extent_definition") or "unknown extent"))

    if d:
        params = {"distance": d}
    elif through:
        # Through All: Fusion does not say which way, so both are tried (see _extrude_ways).
        params = {"through_all": True}
    else:
        # "To object": the extrude runs until it meets something. Saying where that something is
        # keeps the intent -- it still lands on the face rather than near where the face was.
        params = {"to": to}
        off = expr(step.get("to_offset"))
        if off and not str(off).startswith("0"):
            params["to_offset"] = off
    ctx.pop("use_sketch", None)
    faces = step.get("profile_faces") or []
    if not step.get("profiles") and faces:
        # Crosslink 2026-11-15 (evening): the profile is a face of a body (Press Pull).
        if step.get("profile_count") and len(faces) != step["profile_count"]:
            raise Skip("only {} of {} profile faces were recorded".format(len(faces), step["profile_count"]))
        params.update({"faces": [f["point"] for f in faces], "operation": op_of(step)})
        owners = {f.get("body") for f in faces if f.get("body")}
        if len(owners) == 1:
            got = (ctx.get("names") or {}).get(owners.pop())
            if got:
                params["face_body"] = got
    elif not step.get("profiles"):
        # Without a recorded profile the extrude would take whatever sketch came last: in run 6
        # none of the 171 such extrudes came out right. It is a face of the body that Fusion
        # could not report after the extrude had used it (schema 22 reads it rolled back).
        raise Skip("extrude starts from a face of the body, which was not recorded")
    else:
        params.update({"profiles": profiles_param(step, ctx), "operation": op_of(step)})
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    if "profiles" in params and params.get("profiles") is None:
        del params["profiles"]
    t = expr(step.get("taper"))
    if t and not str(t).startswith("0"):
        params["taper"] = t
    if str(step.get("extent_type")) == "2" or step.get("is_symmetric") in (True, "True"):
        params["direction"] = "symmetric"
    d2 = expr(step.get("distance_two"))
    if d2:
        params["distance2"] = d2
    ways = _extrude_ways(step, params)
    moved = _profile_plane_moved(step, ctx) if step.get("profiles") else None
    if moved is not None and "start_offset" not in ways[0]:
        ways.append(dict(ways[0], start_offset="{} mm".format(moved)))
    raised = _extrude_at_height(step, ways[0], ctx)
    out.append({"command": "solid.extrude", "params": ways[0]})
    if raised:
        # Crosslink 17 Dec: the profiles lie off their sketch's plane (schema 28 `z_mm`): the
        # extrude of the curves at their height, drawn on their own, as the last way
        d = _emit_extrude_one_ways(step, ways, ctx)
        d["fallbacks"] = d.get("fallbacks", []) + [raised]
        d["profiles_at_height"] = True
        return d
    if len(ways) == 1:
        return {}
    return _emit_extrude_one_ways(step, ways, ctx)


def _extrude_at_height(step, params, ctx):
    """An extrude whose profiles all lie at one height above their sketch's plane, from a
    sketch of the curves at that height (see _section_at_height) -> its commands, or None."""
    profs = [p for p in step.get("profiles") or [] if isinstance(p, dict)]
    names = {p.get("sketch") for p in profs}
    if not profs or len(names) != 1 or "profiles" not in params or any(
            not p.get("centroid_model") or len(p["centroid_model"]) < 3
            or abs(p["centroid_model"][2]) <= 1e-6 for p in profs):
        return None
    got = _section_at_height(profs, next(iter(names)), ctx, str(step.get("name") or "Extrude"),
                             emit=False)
    if not got:
        return None
    sec, cmds = got
    prm = {k: v for k, v in params.items() if k not in ("start_offset", "targets")}
    prm.update(sketch=sec["sketch"], profiles=sec["profiles"])
    return list(cmds) + [{"command": "solid.extrude", "params": prm}]


def _emit_extrude_one_ways(step, ways, ctx):
    """The other ways of _emit_extrude_one, each with and without its targets."""
    # The first way gets the bodies Fusion changed as its targets in the step loop, and its
    # fallback is then the same way without them; give each other way the same pair.
    chain = []
    for w in ways:
        c = [{"command": "solid.extrude", "params": w}]
        aimed = _with_targets(step, c, ctx) if ctx.get("cli") else None
        if w is ways[0]:
            if aimed:
                chain.append(c)
            continue
        if aimed:
            chain.append(aimed)
        chain.append(c)
    return {"fallbacks": chain, "extent_ways": len(ways)}


def _profile_plane_moved(step, ctx):
    """How far (mm, along the sketch's normal) the plane Fusion's extrude started on lies from
    its sketch's plane as drawn, or None when they are the same plane.

    The extractor reads a sketch as it is at the end of the timeline. A sketch moved onto
    another plane after the extrude (and drawn on further) is drawn there, while the extrude
    started from where its profiles were then (`startExtent.profilePlane`: 120 mm above the
    sketch on one design). The extrude starting that far from the sketch is the last way tried
    (see _extrude_ways): on a sketch attached to a face the two planes can differ though the
    extrude as written matches (a 0.4 mm emboss that matched either way at its step, and the
    offset one was wrong at the end), so the step check only takes it where nothing else fits."""
    if step.get("start_definition") != "ProfilePlaneStartDefinition":
        return None
    pp = (((step.get("x") or {}).get("props") or {}).get("startExtent") or {}).get("profilePlane")
    names = {p.get("sketch") for p in step.get("profiles") or [] if isinstance(p, dict)}
    if not isinstance(pp, dict) or len(names) != 1:
        return None
    fr = (ctx.get("frames") or {}).get(next(iter(names)))
    o, n = pp.get("origin"), pp.get("normal")
    if not isinstance(fr, dict) or not o or not n or len(o) < 3 or len(n) < 3:
        return None
    x, y, so = fr.get("x_dir"), fr.get("y_dir"), fr.get("origin")
    if not x or not y or not so:
        return None
    sn = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    ln = math.sqrt(sum(c * c for c in sn)) or 1.0
    sn = [c / ln for c in sn]
    if abs(abs(sum(a * b for a, b in zip(sn, n))) - 1.0) > 1e-9:
        return None
    d = sum((o[k] - so[k]) * sn[k] for k in range(3))
    return round(d, 6) if abs(d) > 1e-4 else None


def _negated(e):
    """The expression with the opposite sign."""
    e = str(e).strip()
    return e[1:].strip() if e.startswith("-") else "-({})".format(e) if re.search(r"[-+*/ ]", e) else "-" + e


def _extrude_ways(step, params):
    """The ways to write one extrude, the first to be tried first; the extrude as it was written
    before is always among them.

    - Offset start (Fusion's OffsetStartDefinition): the extrude starts `start_offset` from the
      sketch plane along its normal, as SolidCraft's `start_offset` does. It was left out: a
      cut from 1 mm under a floor cut through the floor, a pocket started on the floor
      cut the floor away (-22 % volume).
    - Through All: Fusion records no direction; the normal's side first, then the other.
    - To Object with a second side: Fusion counts the second distance positive against the
      sketch's normal, SolidCraft away from the side the object is on; where the object lies
      against the normal the sign is turned (a rib that ran 10 mm the wrong way).
    - To Object with an offset: Fusion moves the end along the face's normal, SolidCraft past the
      object; against a face that looks back at the extrude the sign is turned.
    Which one is right is told by the step check, not guessed here.
    """
    first = dict(params)
    so = expr(step.get("start_offset"))
    alts = []
    if step.get("start_definition") == "OffsetStartDefinition" and so and \
            not re.match(r"^-?0+(\.0*)?( *mm)?$", str(so).strip()):
        first["start_offset"] = so
        alts.append(dict(params))                                   # as before
    if first.get("through_all") and first.get("direction") != "symmetric":
        alts.insert(0, dict(first, direction="negative"))
    if first.get("to") is not None and first.get("distance2"):
        alts.insert(0, dict(first, distance2=_negated(first["distance2"])))
    if first.get("to") is not None and first.get("to_offset"):
        alts.insert(0, dict(first, to_offset=_negated(first["to_offset"])))
    ways = [first]
    for w in alts:
        if w not in ways:
            ways.append(w)
    return ways


def _sets_of(step, size_keys):
    """One record per edge set. A single Fusion fillet can round groups to different radii, so
    each set becomes its own command rather than being flattened to one size."""
    sets = step.get("edge_sets")
    if sets:
        return [(s["edge_points"], next((expr(s.get(k)) for k in size_keys if s.get(k)), None))
                for s in sets if s.get("edge_points")]
    pts = step.get("edge_points")
    if pts:
        return [(pts, next((expr(step.get(k)) for k in size_keys if step.get(k)), None))]
    return []


def _only_body(step, ctx):
    """The rebuild's name of the one body a feature works on, or None.

    Crosslink 2026-11-15 (evening): where two bodies touch, a point on an edge lies on edges of
    both and SolidCraft asks which body is meant. Fusion recorded the bodies the feature
    touched; when that is exactly one, has one name of its own and one counterpart, name it.
    """
    x = step.get("x") or {}
    bs = x.get("bodies") or []
    if x.get("body_count") != 1 or len(bs) != 1:
        return None
    name = bs[0].get("name")
    if sum(1 for b in ctx.get("fusion_bodies") or [] if b.get("name") == name) != 1:
        return None
    if name in (ctx.get("groups") or {}):
        return None
    return (ctx.get("names") or {}).get(name)


def _round_face_edges(step, full=False):
    """The edges a fillet rounded, read from the faces it made: [(radius_mm, point, edge)].

    Crosslink 16 Dec. Where Fusion's fillet was given a face (all its edges are rounded), or an
    edge it consumed had no start and end, the extractor recorded the face's or the circle's
    origin, which lies on no edge ("no edge at [0, 0, 5]: the nearest edge is 15 mm away"), and
    some steps have no edge picks at all. The round faces are recorded: a cylinder for a straight
    edge, a torus for a circular one. The face's point lies on the arc of the round; the edge it
    replaced lies beyond it seen from the arc's centre, at the radius times the square root of 2
    where the faces met square (the engine snaps a pick to the nearest edge, so another angle is
    near enough). `edge` is (kind, centre, axis, radius) of the line or circle that point is on.
    With `full`, each record also has the name of the Fusion body the round face lies on and the
    face's box.
    """
    out = []
    for f in (step.get("x") or {}).get("faces") or []:
        s = f.get("surface") or {}
        p = f.get("point")
        if not p or s.get("type") not in ("Cylinder", "Torus"):
            continue
        o, a = s.get("origin"), _unit(s.get("axis") or [0, 0, 0])
        if not o or not a:
            continue
        v = [p[i] - o[i] for i in range(3)]
        h = _dot(v, a)
        if s["type"] == "Cylinder":
            r = s.get("radius_mm")
            c = [o[i] + a[i] * h for i in range(3)]
        else:
            r, big = s.get("minor_radius_mm"), s.get("major_radius_mm")
            rad = _unit([v[i] - a[i] * h for i in range(3)])
            if not big or not rad:
                continue
            c = [o[i] + rad[i] * big for i in range(3)]
        if not r:
            continue
        u = [p[i] - c[i] for i in range(3)]
        if abs(_dot(u, u) ** 0.5 - r) > 1e-3 * r + 1e-6:
            continue
        q = [round(c[i] + u[i] * 2 ** 0.5, 9) for i in range(3)]
        if s["type"] == "Cylinder":
            edge = ("line", q, a, 0.0)
        else:
            off = _dot([q[i] - o[i] for i in range(3)], a)
            ctr = [o[i] + a[i] * off for i in range(3)]
            rr = _dot([q[i] - ctr[i] for i in range(3)], [q[i] - ctr[i] for i in range(3)]) ** 0.5
            edge = ("circle", ctr, a, rr)
        out.append((r, q, edge, f.get("body"), f.get("bbox_mm")) if full else (r, q, edge))
    return out


def _off_edge(pt, edge):
    """How far a point is from a line or circle of `_round_face_edges`."""
    kind, c, a, rr = edge
    v = [pt[i] - c[i] for i in range(3)]
    h = _dot(v, a)
    w = [v[i] - a[i] * h for i in range(3)]
    radial = _dot(w, w) ** 0.5
    if kind == "line":
        return radial
    return (h * h + (radial - rr) ** 2) ** 0.5


def _same_radius(a, b):
    return a is not None and b is not None and abs(a - b) <= 1e-6 * max(1.0, abs(a))


def _in_box(p, bb, tol):
    """True when a point lies in a box (min, max corners) grown by `tol`, or no box is known."""
    if not bb or len(bb) != 2:
        return True
    return all(bb[0][i] - tol <= p[i] <= bb[1][i] + tol for i in range(3))


def _set_bodies(step, ctx):
    """Per edge set the rebuild's name of the body it rounds, read from the round faces it made,
    or None where one set's body is not known for certain.

    Crosslink 17 Dec. A fillet over several bodies (one set on each) names none, so where two
    bodies touch, a pick on an edge they share is refused ("lies on edges of 2 bodies, Body2 and
    Body2 (2): name the one to round"). Every round face records its body: the set's body is the
    one whose round face of the set's radius has an edge through the set's picks, beside the
    face (the edges of two bodies' rounds can lie on one line).
    """
    x = step.get("x") or {}
    if (x.get("body_count") or 0) < 2:
        return None
    sets = _sets_of(step, ("radius",))
    radii = _fillet_radii(step)
    if not sets or len(radii) != len(sets):
        return None
    found = _round_face_edges(step, full=True)
    fusion = ctx.get("fusion_bodies") or []
    names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
    out = []
    for (pts, _), r in zip(sets, radii):
        tol = max(0.5 * (r or 0.0), 0.05)
        on = {b for rr, _, e, b, bb in found
              if _same_radius(rr, r) and any(_off_edge(p, e) <= tol and _in_box(p, bb, tol)
                                             for p in pts)}
        if len(on) != 1:
            return None
        name = on.pop()
        if not name or name in groups or not names.get(name) or \
                sum(1 for b in fusion if b.get("name") == name) != 1:
            return None
        out.append(names[name])
    return out


def _round_face_mids(step):
    """For each round face of `_round_face_edges`: (radius_mm, point, edge), the point in the
    middle of the edge the face replaced where its box tells (the middle of the box carried onto
    the line, or out onto the circle), else the point beside the face's own point."""
    out = []
    for r, q, edge, _, bb in _round_face_edges(step, full=True):
        kind, c, a, rr = edge
        if bb and len(bb) == 2:
            m = [(bb[0][i] + bb[1][i]) / 2.0 for i in range(3)]
            v = [m[i] - c[i] for i in range(3)]
            h = _dot(v, a)
            if kind == "line":
                q = [round(c[i] + a[i] * h, 9) for i in range(3)]
            else:
                w = [v[i] - a[i] * h for i in range(3)]
                n = _dot(w, w) ** 0.5
                if n > 0.2 * rr:        # not a whole circle (its box is centred on the axis)
                    q = [round(c[i] + w[i] / n * rr, 9) for i in range(3)]
        out.append((r, q, edge))
    return out


def _by_radius(cmds, radii, chains=None):
    """One fillet command per radius and body, the largest radius first (see emit_fillet).
    `chains`: per command False where Fusion rounded the set without its tangent chain."""
    groups, order = {}, []
    for k, (c, r) in enumerate(zip(cmds, radii)):
        key = (round(r, 9), c["params"].get("body"))
        if key not in groups:
            groups[key] = dict(c, params=dict(c["params"], edges=[]))
            order.append(key)
            groups[key]["_chain"] = []
        g = groups[key]
        for p in c["params"]["edges"]:
            if p not in g["params"]["edges"]:
                g["params"]["edges"].append(p)
        g["_chain"].append(chains[k] if chains else None)
    out = []
    for key in sorted(order, key=lambda kk: -kk[0]):
        g = groups[key]
        ch = g.pop("_chain")
        if ch and all(x is False for x in ch):
            g["params"]["tangent_chain"] = False
        out.append(g)
    return out


def _given_face_picks(step):
    """Per edge set (in the order of `_sets_of`) its picks with each face the set was given
    replaced by points on that face's edges, or None where no set was given a face.

    Crosslink 19 Dec. A fillet or chamfer set can be given a face, and Fusion then rounds every
    edge of it; the set's pick for the face is the origin of its surface, which lies on no edge
    ("no edge at [120, 0, 12]: the nearest edge is 8.723 mm away") or snaps to the wrong one
    ("the edge at ... is smooth"). Schema 28 records each such face with a point on each of its
    edges (`given`: one record per item of the set, `edge_points` per face). A set given a
    feature (every edge it made) has no such points: then None.
    """
    raw = [s for s in step.get("edge_sets") or [] if s.get("edge_points")]
    out, faces = [], False
    for s in raw:
        given, pts = s.get("given") or [], s["edge_points"]
        kinds = {g.get("kind") for g in given}
        if not given or kinds == {"edge"}:
            out.append(list(pts))
            continue
        if not kinds <= {"edge", "face"} or \
                any(g.get("kind") == "face" and not g.get("edge_points") for g in given):
            return None
        if kinds == {"face"}:
            pairs = [(None, g) for g in given]
        elif len(given) == len(pts):
            pairs = list(zip(pts, given))
        else:                       # an edge's point is missing: which pick is whose is not known
            return None
        new = []
        for p, g in pairs:
            for q in (g["edge_points"] if g.get("kind") == "face" else [p]):
                if q not in new:
                    new.append(list(q))
        faces = True
        out.append(new)
    return out if faces else None


def _fillet_radii(step):
    """The radius in mm of each edge set, in the order of `_sets_of` (None where unknown)."""
    raw = [s for s in step.get("edge_sets") or [] if s.get("edge_points")]
    if raw:
        return [(s.get("radius") or {}).get("value_mm") for s in raw]
    return [(step.get("radius") or {}).get("value_mm")] if step.get("edge_points") else []


def _fillets_from_faces(step, body):
    """Commands for a fillet whose edges were not recorded, from the round faces it made."""
    items = ((((step.get("x") or {}).get("props") or {}).get("edgeSets") or {}).get("items")
             or [])
    found = _round_face_edges(step)
    cmds, used = [], set()
    for it in items:
        rad = it.get("radius") or {}
        size, val = rad.get("expression"), rad.get("value")
        if not size or val is None or it.get("type") != "ConstantRadiusFilletEdgeSet":
            return []
        pts = [q for k, (r, q, _) in enumerate(found)
               if k not in used and _same_radius(r, val * 10.0)]
        used.update(k for k, (r, q, _) in enumerate(found) if _same_radius(r, val * 10.0))
        if not pts:
            continue
        params = {"edges": pts, "radius": size}
        if body:
            params["body"] = body
        cmds.append({"command": "solid.fillet", "params": params})
    return cmds if cmds and len(used) == len(found) else []


def _straight_first(plain, radii, found):
    """The fillet's commands with the straight edges rounded first, then the others, or None.

    Crosslink 19 Dec. The rim of a window cut through a curved wall (two upright straight edges,
    two arcs along the wall) rounded in one command is refused where the wall came in from a
    Fusion state or base feature ("SMLib's result is not a closed solid", "the fillet is larger
    than the faces beside its edges allow"); with the straight edges rounded first, the arcs'
    rounds then run into theirs and both build, with what Fusion made (on one design within
    0.004 mm of Fusion's state everywhere). The arcs first are refused. The same edges, radii and
    bodies, only in two commands: the straight edges are those beside a cylinder round face
    Fusion made (see _round_face_edges); each set keeps its own command and radius.
    """
    if not found or len(radii) != len(plain):
        return None
    first, rest = [], []
    for c, r in zip(plain, radii):
        line, other = [], []
        for p in c["params"]["edges"]:
            on = [e for rr, _, e in found
                  if (r is None or _same_radius(rr, r)) and _off_edge(p, e) <= max(0.5 * rr, 0.05)]
            (line if on and all(e[0] == "line" for e in on) else other).append(p)
        if line:
            first.append(dict(c, params=dict(c["params"], edges=line)))
        if other:
            rest.append(dict(c, params=dict(c["params"], edges=other)))
    if not first or not rest:
        return None
    return first + rest


def emit_fillet(step, out, ctx):
    sets = _sets_of(step, ("radius",))
    if not sets:
        # Crosslink 16 Dec: no edge was recorded, but the round faces were (see _round_face_edges)
        made = _fillets_from_faces(step, _only_body(step, ctx))
        if not made:
            raise Skip("no edge geometry captured ({} edges referenced)".format(
                step.get("edge_count", "?")))
        out.extend(made)
        return {"edge_sets": len(made), "edges": sum(len(c["params"]["edges"]) for c in made),
                "edges_from_faces": True}
    made = 0
    mark = len(out)
    for pts, size in sets:
        size = size or expr(step.get("radius"))
        if not size:
            continue
        params = {"edges": pts, "radius": size}
        if _only_body(step, ctx):
            params["body"] = _only_body(step, ctx)
        out.append({"command": "solid.fillet", "params": params})
        made += 1
    if not made:
        raise Skip("no radius expression on any edge set")
    detail = {"edge_sets": made, "edges": sum(len(p) for p, _ in sets)}
    if made != len(sets):
        return detail
    plain = list(out[mark:])
    ways = []
    # Crosslink 16 Dec. A pick off every edge Fusion rounded (the origin of a face Fusion was
    # given, see _round_face_edges) is replaced by points on the edges the round faces were made
    # from; picks on those edges stay as they are.
    found = _round_face_edges(step)
    radii = _fillet_radii(step)
    if found and len(radii) == len(plain):
        fixed, changed, taken = [], False, set()
        for c, r in zip(plain, radii):
            mine = [(k, q, e) for k, (rr, q, e) in enumerate(found)
                    if _same_radius(rr, r) and k not in taken]
            tol = max(0.5 * (r or 0.0), 0.05)
            keep = [p for p in c["params"]["edges"] if any(_off_edge(p, e) <= tol for _, _, e in mine)]
            if len(keep) < len(c["params"]["edges"]) and mine:
                add = [q for _, q, e in mine if not any(_off_edge(p, e) <= tol for p in keep)]
                taken.update(k for k, _, _ in mine)
                c = dict(c, params=dict(c["params"], edges=keep + add))
                changed = True
            fixed.append(c)
        if changed:
            ways.append(fixed)
            detail["edges_from_faces"] = True
    if len(radii) == len(plain) and all(r for r in radii):
        # Crosslink 17 Dec. Fusion rounds all the sets of one fillet together; the rebuild makes
        # one command per set, in order. Where an earlier set's tangent chain runs on into an
        # edge a later set picks (a rim rounded 2 mm all round once its corners are rounded
        # 10 mm), the earlier command has rounded that edge already and the later pick finds the
        # smooth seam beside it ("the edge at ... is smooth: its faces meet tangentially"). The
        # sets of one radius as one command, the largest radius first, round each edge once and
        # the corners before the rims that run round them.
        merged = _by_radius(plain, radii)
        if [c["params"]["radius"] for c in merged] != [c["params"]["radius"] for c in plain]:
            ways.append(merged)
        # Where the extractor recorded one point for several edges of a set (the corner they
        # meet at, the same point five times) the other edges are not picked at all. The round
        # faces Fusion made say which edges it rounded: a point in the middle of each such edge
        # (_round_face_mids), all edges of one radius in one command as above, and without the
        # tangent chains where Fusion rounded the sets without them.
        mids = _round_face_mids(step)
        items = ((((step.get("x") or {}).get("props") or {}).get("edgeSets") or {})
                 .get("items") or [])
        chains = [it.get("isTangentChain") for it in items] if len(items) == len(plain) else None
        bodies = {}
        for c, r in zip(plain, radii):
            bodies.setdefault(round(r, 9), set()).add(c["params"].get("body"))
        if mids and all(len(b) == 1 for b in bodies.values()) and \
                all(any(_same_radius(rr, r) for rr, _, _ in mids) for r in radii):
            whole = [dict(c, params=dict(c["params"], edges=[q for rr, q, _ in mids
                                                             if _same_radius(rr, r)]))
                     for c, r in zip(plain, radii)]
            whole = _by_radius(whole, radii, chains)
            if whole != plain and whole not in ways:
                ways.append(whole)
                detail["edges_from_faces"] = True
    # Crosslink 16 Dec. SolidCraft rounds the edges of one command together and refuses where the
    # round of one edge would break through a wall that the round of another edge fills (an
    # inside and an outside corner of a thin wall, both at the wall's own radius: "the blend would
    # break through a wall into the hollow behind it"). Rounded one edge at a time in the right
    # order, it builds. Which edge goes first is not recorded: the reverse order is tried first,
    # then the order given.
    picks = [(c, p) for c in plain for p in c["params"]["edges"]]
    if 1 < len(picks) <= 12:
        one = [dict(c, params=dict(c["params"], edges=[p])) for c, p in picks]
        ways += [one[::-1], one]
    straight = _straight_first(plain, radii, found)
    if straight:
        ways.append(straight)
    # Crosslink 17 Dec: each set on the body its round faces lie on (see _set_bodies), first
    # among the other ways, which are built as before when it does not help.
    own = None if any("body" in c["params"] for c in plain) else _set_bodies(step, ctx)
    if own:
        ways.insert(0, [dict(c, params=dict(c["params"], body=b)) for c, b in zip(plain, own)])
        detail["set_bodies"] = True
    # Crosslink 19 Dec: the edges of each face a set was given (see _given_face_picks), first
    # among the other ways, on the sets' own bodies where those are known.
    given = _given_face_picks(step)
    if given and len(given) == len(plain):
        way = [dict(c, params=dict(c["params"], edges=g)) for c, g in zip(plain, given)]
        if own:
            way = [dict(c, params=dict(c["params"], body=b)) for c, b in zip(way, own)]
        if way != plain:
            ways.insert(0, way)
            detail["edges_from_given_faces"] = True
    if ways:
        detail["fallbacks"] = ways
    return detail


def _chamfer_shapes(step):
    """Per edge set: (second distance, angle, flipped) of a Fusion chamfer that is not an equal
    distance one, or None. In the order of `_sets_of`."""
    raw = [s for s in step.get("edge_sets") or [] if s.get("edge_points")]
    if not raw:
        return []
    props = [it for it in ((((step.get("x") or {}).get("props") or {}).get("edgeSets") or {})
                           .get("items") or [])]
    out = []
    for k, s in enumerate(raw):
        d2, ang = expr(s.get("distance2")), expr(s.get("angle"))
        flipped = bool(props[k].get("isFlipped")) if k < len(props) and len(props) == len(raw) \
            else False
        out.append((d2, ang, flipped) if (d2 or ang) else None)
    return out


def _bevel_rim_picks(step, ctx, d):
    """The bevel faces' points of an equal-distance chamfer, with a pick on the rim of each
    cylinder a bevel point lies beside -> [points] or None.

    Crosslink 20 Dec. Where a chamfer was given a face (every edge of it is cut) and the extractor
    recorded only the face's own point (schema 27: on no edge), the bevel faces it made are the
    record of its edges: `x.faces`, or for more than 400 faces only their points (`face_points`).
    A point on a bevel lies d/2 from both faces its edge joined, so it picks that edge, except on
    the full ring a hole's or a boss's rim was bevelled into: there Fusion's point lies on the
    ring's seam, at the angle where the cylinder beside it has its own seam, and the cylinder's
    seam is nearer (d/2) than the rim (d/2 times the square root of 2): SolidCraft skips the pick
    as a smooth edge ("8 edges skipped") and the rim is left sharp. The cylinders Fusion made in
    earlier steps are recorded (axis, radius, box), and so are the circles of earlier sketches
    (a hole or boss extruded from one): a bevel point d/2 off such a cylinder and d/2 from one of
    its ends is beside that end's rim (for a circle, whose cylinder's ends are not known, both
    places d/2 either side are picked: each lies on that rim or on the wall beside it, nearest
    that rim), and a point on the rim d/2 along it from the
    point's angle picks it (not a quarter turn: on the half circle of a slot's end, whose bevel
    point lies in its middle, that is the corner where it meets the slot's side, "where 2 edges
    meet"). Measured on a plate chamfered on both faces (496 bevels, 8 of them rims):
    with those 8 rims picked so, its volume, area and faces are Fusion's.
    """
    x = step.get("x") or {}
    if x.get("faces"):
        pts = [f.get("point") for f in x["faces"]
               if (f.get("surface") or {}).get("type") in ("Plane", "Cone") and f.get("point")]
        src = "faces"
    elif step.get("face_pick_source") == "faces" and step.get("face_points") and \
            len(step["face_points"]) == x.get("face_count"):
        pts, src = step["face_points"], "face_points"
    else:
        return None
    if not pts or not d or d <= 0:
        return None
    tol = 1e-3 * max(1.0, d)
    cyls = []
    me = step.get("index")
    for st in ctx.get("timeline") or []:
        if me is None or st.get("index") is None or st["index"] >= me or st.get("suppressed"):
            continue
        for f in (st.get("x") or {}).get("faces") or []:
            s = f.get("surface") or {}
            a = _unit(s.get("axis") or [0.0, 0.0, 0.0])
            bb = f.get("bbox_mm")
            if s.get("type") != "Cylinder" or not a or not s.get("origin") or \
                    not s.get("radius_mm") or not bb or len(bb) != 2:
                continue
            o = s["origin"]
            hs = [_dot([(bb[i >> k & 1][k]) - o[k] for k in range(3)], a) for i in range(8)]
            cyls.append((o, a, s["radius_mm"], (min(hs), max(hs))))
        sk = st.get("sketch") if st.get("entity") == "Sketch" else None
        fr = plane_frame(sk) if sk else None
        if fr:
            # a circle of a sketch: a hole or a boss extruded from it is a cylinder about its
            # centre, along the sketch's normal; where it ends is not known (either side below)
            a = _unit(_cross(fr["x_dir"], fr["y_dir"]))
            for c in sk.get("curves") or []:
                ctr, r = c.get("center"), c.get("radius_mm")
                if c.get("type") != "circle" or c.get("construction") or not ctr or not r or not a:
                    continue
                o = [fr["origin"][k] + fr["x_dir"][k] * ctr[0] + fr["y_dir"][k] * ctr[1]
                     for k in range(3)]
                cyls.append((o, a, r, None))
    rims = []
    for p in pts:
        for o, a, r, ends in cyls:
            v = [p[k] - o[k] for k in range(3)]
            h = _dot(v, a)
            w = [v[k] - a[k] * h for k in range(3)]
            rad = _dot(w, w) ** 0.5
            if rad < 1e-9 or abs(abs(rad - r) - d / 2.0) > tol:
                continue
            u = [c / rad for c in w]
            t = _cross(a, u)
            if ends:
                # a step along the rim off the seam (the face may be part of a ring)
                phi = min(d / 2.0, r * math.pi / 8.0) / r
                at = [e for e in ends if abs(abs(h - e) - d / 2.0) <= tol]
            else:
                phi = math.pi / 2.0     # a full circle: a quarter turn off the seam
                at = [h - d / 2.0, h + d / 2.0]
            cs, sn = math.cos(phi), math.sin(phi)
            for end in at:
                q = [round(o[k] + a[k] * end + (u[k] * cs + t[k] * sn) * r, 9) for k in range(3)]
                if q not in rims:
                    rims.append(q)
    out = [list(p) for p in pts]
    if src == "faces" and not rims:
        return None                      # the bevel way of 17 Dec, as it is
    out += [q for q in rims if q not in out]
    return out if len(out) <= 1000 else None


def emit_chamfer(step, out, ctx):
    sets = _sets_of(step, ("distance", "radius"))
    if not sets:
        raise Skip("no edge geometry captured ({} edges referenced)".format(
            step.get("edge_count", "?")))
    shapes = _chamfer_shapes(step)
    made = 0
    mark = len(out)
    for pts, size in sets:
        size = size or expr(step.get("distance")) or expr(step.get("radius"))
        if not size:
            continue
        params = {"edges": pts, "distance": size}
        if _only_body(step, ctx):
            params["body"] = _only_body(step, ctx)
        out.append({"command": "solid.chamfer", "params": params})
        made += 1
    if not made:
        raise Skip("no chamfer distance on any edge set")
    detail = {"edge_sets": made, "edges": sum(len(p) for p, _ in sets)}
    if any(shapes) and len(shapes) == len(sets) == made:
        # A chamfer of two distances, or of a distance and an angle (16 Dec): written before as
        # an equal-distance one, which cut a different bevel (+16 % on a disc chamfered at 70°).
        # Which face Fusion measures from does not map onto SolidCraft's choice (the face facing
        # up most, `flip` the other): both are tried, first the one that matched where Fusion's
        # `isFlipped` was false in the library (SolidCraft's `flip`), and the equal-distance
        # chamfer as before comes last.
        plain = list(out[mark:])
        ways = []
        for flip_first in (True, False):
            way = []
            for c, shp in zip(plain, shapes):
                p = dict(c["params"])
                if shp:
                    d2, ang, flipped = shp
                    if d2:
                        p["distance2"] = d2
                    else:
                        p["angle"] = ang
                    if flipped != flip_first:
                        p["flip"] = True
                way.append({"command": "solid.chamfer", "params": p})
            ways.append(way)
        out[mark:] = ways[0]
        detail["fallbacks"] = [ways[1], plain]
        given = _given_face_picks(step)
        if given and len(given) == len(plain):        # the edges of the faces given (19 Dec)
            detail["fallbacks"] = [ways[1]] + [[dict(c, params=dict(c["params"], edges=g))
                                                for c, g in zip(w, given)] for w in ways] + [plain]
            detail["edges_from_given_faces"] = True
        detail["chamfer_shape"] = "angle" if any(s and s[1] for s in shapes) else "two distances"
        return detail
    # Crosslink 17 Dec. As for fillets (see _round_face_edges), the extractor recorded for some
    # edges a point on none (the corner a rounded corner's rim stood in for: "is equally near 2
    # edges, 4.151 mm from each"). The bevel faces Fusion made are recorded: each lies along the
    # edge it replaced, its point within the chamfer's distance of that edge, so a point on each
    # face picks the edges Fusion bevelled (the step check says whether it did). Tried after the
    # picks as recorded, for a chamfer of one equal distance.
    plain = list(out[mark:])
    bevels = [f.get("point") for f in (step.get("x") or {}).get("faces") or []
              if (f.get("surface") or {}).get("type") in ("Plane", "Cone") and f.get("point")]
    if bevels and not any(shapes) and len({json.dumps(c["params"], sort_keys=True)
                                            for c in [dict(c, params=dict(c["params"], edges=None))
                                                      for c in plain]}) == 1:
        way = [dict(plain[0], params=dict(plain[0]["params"], edges=[list(p) for p in bevels]))]
        if way != plain:
            detail["fallbacks"] = [way]
    # Crosslink 19 Dec: the edges of each face a set was given (see _given_face_picks), first
    # among the other ways.
    given = _given_face_picks(step)
    if given and made == len(sets) and len(given) == len(plain):
        way = [dict(c, params=dict(c["params"], edges=g)) for c, g in zip(plain, given)]
        if way != plain:
            detail["fallbacks"] = [way] + detail.get("fallbacks", [])
            detail["edges_from_given_faces"] = True
    # Crosslink 20 Dec: the bevel faces' points with the rims beside them (_bevel_rim_picks),
    # last of all ways, for a chamfer of one equal distance (its sets in one command).
    dist = [(s.get("distance") or {}).get("value_mm")
            for s in step.get("edge_sets") or [] if s.get("edge_points")] or \
        [(step.get("distance") or {}).get("value_mm")]
    if not any(shapes) and len(set(dist)) == 1 and dist[0] and \
            len({json.dumps(dict(c["params"], edges=None), sort_keys=True) for c in plain}) == 1:
        pick = _bevel_rim_picks(step, ctx, dist[0])
        if pick:
            way = [dict(plain[0], params=dict(plain[0]["params"], edges=pick))]
            if way != plain and way not in detail.get("fallbacks", []):
                detail["fallbacks"] = detail.get("fallbacks", []) + [way]
                detail["edges_from_bevel_rims"] = True
                # edges picked from what the step made, not from Fusion's record of them: kept
                # only where the step changed each body's volume and faces as Fusion's did, and
                # never kept unmatched (way k is tried as fb_next k + 1)
                at = len(detail["fallbacks"])
                detail["strict_ways"] = list(detail.get("strict_ways") or []) + [at]
                detail["faces_ways"] = list(detail.get("faces_ways") or []) + [at]
    return detail


def _opened_faces(step, ctx):
    """Where a shell was opened, worked out from the cavity it left.

    Crosslink 2026-11-15. The faces a shell removes are gone after the step and were not read
    before it, so the recorded points lie on the new inner walls (the engine: "no face at").
    The cavity's box reaches the body's own box exactly on the opened sides; a point in the
    middle of each such side lies on the removed face for the box-like bodies this covers. The
    lockstep check after the step catches the cases where it does not.
    """
    x = step.get("x") or {}
    inner = [f.get("bbox_mm") for f in x.get("faces") or [] if f.get("bbox_mm")]
    bodies = x.get("bodies") or []
    if not inner or len(bodies) != 1 or not bodies[0].get("bbox_mm") or \
            len(inner) != x.get("face_count"):
        return None
    lo = [min(b[0][k] for b in inner) for k in range(3)]
    hi = [max(b[1][k] for b in inner) for k in range(3)]
    blo, bhi = bodies[0]["bbox_mm"]
    mid = [(lo[k] + hi[k]) / 2.0 for k in range(3)]
    pts = []
    for k in range(3):
        for edge, body_edge in ((lo[k], blo[k]), (hi[k], bhi[k])):
            if abs(edge - body_edge) < 1e-6:
                q = list(mid)
                q[k] = body_edge
                pts.append([round(v, 9) for v in q])
    return pts or None


def _shell_inputs(step, ctx):
    """The shell's own selection as Fusion recorded it before the step: the faces it opened
    (a point on each), or the body it hollowed closed. -> params or None."""
    x = step.get("x") or {}
    ie = (x.get("inputs") or {}).get("inputEntities")
    if not isinstance(ie, dict):
        return None
    items = ie.get("items") or []
    if not items or ie.get("count", 0) > len(items):
        return None
    kinds = {(it or {}).get("_") for it in items}
    if kinds == {"face"} and all((it.get("face") or {}).get("point") for it in items):
        return {"faces": [it["face"]["point"] for it in items]}
    if kinds == {"body"} and len(items) == 1:
        got = (ctx.get("names") or {}).get((items[0].get("body") or {}).get("name"))
        if got:
            return {"faces": [], "body": got}
    return None


def emit_shell(step, out, ctx):
    pts = _opened_faces(step, ctx) or step.get("face_points") or []
    t = expr(step.get("thickness"))
    if not t:
        raise Skip("no thickness expression")
    old = {"command": "solid.shell", "params": {"faces": pts, "thickness": t,
                                                "direction": "inside"}}
    # The faces Fusion's shell names itself (or the body of a closed shell), with its tangent
    # chain setting, go first; the faces worked out from the cavity stay as the fallback.
    picked = _shell_inputs(step, ctx)
    if picked is not None:
        params = dict(picked, thickness=t, direction="inside")
        if ((step.get("x") or {}).get("props") or {}).get("isTangentChain") and params["faces"]:
            params["tangent_chain"] = True
        per_body = _shell_per_body(step, params)
        if params != old["params"]:
            out.append({"command": "solid.shell", "params": params})
            detail = {"faces": len(params["faces"]), "faces_from": "shell inputs",
                      "fallback": [old]}
            if per_body:
                detail["fallbacks"] = [[old], per_body]
            return detail
    out.append(old)
    return {"faces": len(pts)}


def _shell_per_body(step, params):
    """Crosslink 19 Dec (e-comb): Fusion shells the faces of several bodies in one feature, each
    body on its own (two tubes opened at both ends); SolidCraft refuses faces on more than one
    body ("shell one body at a time"). The same shell as one command per body, its faces grouped
    by the body Fusion names for each, in Fusion's order. -> [commands] or None (one body)."""
    ie = ((step.get("x") or {}).get("inputs") or {}).get("inputEntities") or {}
    items = ie.get("items") or []
    if not params.get("faces") or len(items) != len(params["faces"]):
        return None
    groups = {}
    for it, pt in zip(items, params["faces"]):
        b = ((it or {}).get("face") or {}).get("body")
        if not b:
            return None
        groups.setdefault(b, []).append(pt)
    if len(groups) < 2:
        return None
    return [{"command": "solid.shell", "params": dict(params, faces=pts)} for pts in groups.values()]


def emit_draft(step, out, ctx):
    pts = step.get("face_points")
    if not pts:
        raise Skip("no face geometry captured")
    a = expr(step.get("angle"))
    if not a:
        raise Skip("no draft angle expression")
    out.append({"command": "solid.draft",
                "params": {"faces": pts, "angle": a, "neutral": "XY"}})
    return {"faces": len(pts)}


def world_axis(axis):
    """Name the world axis a revolve turns about, or None if it is not one of them.

    Only X, Y and Z through the origin can be named. A parallel axis offset from the origin is
    a different axis entirely, so it has to be refused rather than rounded to the nearest name --
    the earlier version guessed "x" unconditionally, which silently produced the wrong solid.
    """
    if not axis or not axis.get("start") or not axis.get("end"):
        return None
    s, e = axis["start"], axis["end"]
    d = [e[i] - s[i] for i in range(3)]
    length = sum(c * c for c in d) ** 0.5
    if length < 1e-9:
        return None
    d = [c / length for c in d]
    for i, name in enumerate("XYZ"):
        if abs(abs(d[i]) - 1.0) > 1e-6:
            continue
        # Aligned with this axis; it must also pass through the origin to *be* that axis.
        off = [s[j] for j in range(3) if j != i]
        if max(abs(v) for v in off) <= 1e-6:
            return name
        return None
    return None


def axis_lies_in(frame, name):
    """Is world axis `name` contained in this sketch plane?

    A revolve turns a profile about an axis in its own plane; naming an axis that merely exists
    in the world gets the right-sounding answer and the wrong solid, which the engine then
    rejects with "the Y axis does not lie in the sketch plane".
    """
    if not frame:
        return True  # unknown plane: let the engine judge it rather than refuse wrongly
    i = "XYZ".index(name)
    d = [1.0 if j == i else 0.0 for j in range(3)]
    x, y, o = frame["x_dir"], frame["y_dir"], frame["origin"]
    # Plane normal, then: the direction must be perpendicular to it and the origin must be on it.
    n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    if abs(sum(n[k] * d[k] for k in range(3))) > 1e-6:
        return False
    return abs(sum(n[k] * o[k] for k in range(3))) <= 1e-6


def emit_revolve(step, out, ctx):
    axis = step.get("axis")
    # Crosslink 2026-11-15 (evening): an axis that is a sketch line is recorded in that
    # sketch's own coordinates. Example: a line along the sketch's y on the XZ plane is the
    # world Z axis, and was read as "Y". Bring it into the world through the sketch's frame.
    ax_sketch = (((step.get("x") or {}).get("props") or {}).get("axis") or {}).get("sketch")
    frame = (ctx.get("frames") or {}).get(ax_sketch) if ax_sketch else None
    if axis and axis.get("kind") == "SketchLine" and frame and axis.get("start") and axis.get("end"):
        def world(q):
            return [frame["origin"][k] + q[0] * frame["x_dir"][k] + q[1] * frame["y_dir"][k]
                    for k in range(3)]
        axis = dict(axis, start=world(axis["start"]), end=world(axis["end"]))
    name = world_axis(axis)
    if not name:
        if not axis or not axis.get("start") or not axis.get("end"):
            raise Skip("axis is not a world axis through the origin (no axis captured)")
        d = [axis["end"][k] - axis["start"][k] for k in range(3)]
        ln = sum(c * c for c in d) ** 0.5
        if ln < 1e-9:
            raise Skip("revolve axis has no length")
        name = {"origin": [round(v, 9) for v in axis["start"]], "dir": [round(c / ln, 12) for c in d]}
    else:
        for prof in step.get("profiles") or []:
            pframe = (ctx.get("frames") or {}).get(prof.get("sketch"))
            if not axis_lies_in(pframe, name):
                raise Skip("the {} axis does not lie in sketch {}'s plane".format(
                    name, prof.get("sketch")))
    ctx.pop("use_sketch", None)
    params = {"axis": name, "angle": expr(step.get("angle"), "360 deg"),
              "profiles": profiles_param(step, ctx), "operation": op_of(step)}
    if ctx.get("use_sketch"):
        params["sketch"] = ctx.pop("use_sketch")
    a2 = expr(step.get("angle2"))
    if a2:
        params["angle2"] = a2
    if str(step.get("extent_type")) == "2" or step.get("is_symmetric") in (True, "True"):
        params["direction"] = "symmetric"
    out.append({"command": "solid.revolve", "params": params})
    return {"axis": name}


def emit_offset_faces(step, out, ctx):
    pts = step.get("face_points")
    # Crosslink 2026-11-15: prefer the faces read before the step. The older points lie on the
    # faces after they moved, where the rebuild has nothing yet.
    ins = ((step.get("x") or {}).get("inputs") or {}).get("inputFaces")
    read_before = False
    if isinstance(ins, dict) and ins.get("_") == "list" and ins.get("items") and \
            ins.get("count") == len(ins["items"]):
        before = [it["face"].get("point") for it in ins["items"]
                  if isinstance(it, dict) and it.get("_") == "face"]
        if len(before) == len(ins["items"]) and all(before):
            pts, read_before = before, True
    if not pts:
        raise Skip("no face geometry captured ({} faces referenced)".format(
            step.get("face_count", "?")))
    d = expr(step.get("distance"))
    if not d:
        raise Skip("no offset distance expression")
    plain = [{"command": "solid.offset_face", "params": {"faces": pts, "distance": d}}]
    aimed = _offset_by_body(ins, pts, d, ctx) if read_before else None
    # 16 Dec: the faces are picked on the bodies Fusion moved them on. Without `body` a point on
    # two bodies at once (the faces where two halves of a split touch, a body and the copy it was
    # cut from) went to the wrong one or was refused ("on Body1 and Body1 (1) at once"), and the
    # faces of two bodies in one command were refused ("no face at" the second body's point).
    ways = [aimed] if aimed and aimed != plain else [plain]
    # A flat face that is offset moves along its normal. Where SolidCraft refuses the offset
    # ("the face may move in too far: no room could be shown"), it often moves the same face
    # with solid.transform_face, by the same distance, which stays an expression. Another
    # command may extend the faces around differently, so such a move must also change the
    # body's volume by what Fusion's offset did (strict_ways). Then a flat face is pushed or
    # pulled as an extrude of the face by the distance (a cut inward, a join outward): where
    # the face's neighbours stand square to it that is the same solid, and a boolean goes
    # through where the local operation is refused (a face pushed down through a cross hole).
    moves = _offset_as_moves(step, ins, d, aimed) if read_before else []
    if moves:
        moves.append(_offset_as_extrudes(step, ins, d, aimed))
    # 19 Dec: flat faces that end the body along their normal and move into it are a cut of the
    # body at the plane they move to (see _offset_as_plane_cut); a split goes through where the
    # offset and the extrude cut are refused (a face beside curved faces of a converted mesh).
    cut = _offset_as_plane_cut(step, ins, d, aimed) if read_before else None
    if cut:
        moves.append(cut)
    strict = list(range(len(ways), len(ways) + len(moves)))
    ways += moves
    # The command as it was written before comes last: where nothing else matches, the step
    # ends as it did then (a frozen state takes over from that build, as before).
    if len(ways) > 1 or ways[0] is not plain:
        ways.append(plain)
    out.extend(ways[0])
    detail = {"faces": len(pts)}
    if aimed and ways[0] is aimed:
        detail["face_bodies"] = len(aimed)
    if len(ways) > 1:
        detail["fallbacks"] = ways[1:]
    if strict:
        detail["strict_ways"] = strict
    return detail


def _offset_by_body(ins, pts, d, ctx):
    """One solid.offset_face per Fusion body the faces were on, each naming the rebuild's body,
    or None when a body has no single counterpart in the rebuild."""
    names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
    by = []
    for it, p in zip(ins["items"], pts):
        fb = it["face"].get("body")
        got = names.get(fb) if fb else None
        if not got or len(groups.get(fb) or [got]) != 1:
            return None
        for b, faces in by:
            if b == got:
                faces.append(p)
                break
        else:
            by.append((got, [p]))
    return [{"command": "solid.offset_face", "params": {"faces": faces, "distance": d, "body": b}}
            for b, faces in by]


def _scaled(c, d):
    """The length c * (d) as an expression: the move follows d when its parameter changes."""
    if abs(c) < 1e-12:
        return "0 mm"
    if abs(c - 1) < 1e-12:
        return "({})".format(d)
    if abs(c + 1) < 1e-12:
        return "-({})".format(d)
    return "{} * ({})".format(repr(round(c, 12)), d)


def _offset_as_moves(step, ins, d, aimed):
    """The offset of flat faces written as solid.transform_face moves, or [] when a face is not
    flat. -> a list of ways to write it: one when the side every face moves to is known, else two.

    An offset moves a face outward of the body by a positive distance. Fusion's plane normal is
    the surface's, which may point into the body, so the side is read from where the face was
    after the step (`x.faces`); where that is not recorded, both sides are offered and the step's
    check against Fusion's bodies keeps the one that matches."""
    dv = (step.get("distance") or {}).get("value_mm")
    if not isinstance(dv, (int, float)) or abs(dv) < 1e-9:
        return []
    body_at = {}
    for c in aimed or []:
        for p in c["params"]["faces"]:
            body_at[tuple(p)] = c["params"]["body"]
    after = [f for f in ((step.get("x") or {}).get("faces") or [])
             if isinstance(f, dict) and (f.get("surface") or {}).get("type") == "Plane"]
    faces, signs = [], []
    for it in ins["items"]:
        f = it["face"]
        sf = f.get("surface") or {}
        n, o = sf.get("normal"), sf.get("origin")
        if sf.get("type") != "Plane" or not n or not o or not f.get("point"):
            return []
        ln = sum(c * c for c in n) ** 0.5
        n = [c / ln for c in n]
        sides = set()
        for g in after:
            sg = g["surface"]
            n2, o2 = sg.get("normal"), sg.get("origin")
            if not n2 or not o2 or g.get("body") != f.get("body"):
                continue
            ln2 = sum(c * c for c in n2) ** 0.5
            if abs(abs(sum(n[k] * n2[k] / ln2 for k in range(3))) - 1) > 1e-9:
                continue
            gap = sum((o2[k] - o[k]) * n[k] for k in range(3))
            for s in (1, -1):
                if abs(gap - s * dv) <= 1e-4 * max(1.0, abs(dv)):
                    # the face it became lies over the face it was (moved back by the offset)
                    q = [g["point"][k] - s * dv * n[k] for k in range(3)]
                    lo, hi = (f.get("bbox_mm") or [None, None])
                    if lo and hi and all(lo[k] - abs(dv) - 1e-3 <= q[k] <= hi[k] + abs(dv) + 1e-3
                                         for k in range(3)):
                        sides.add(s)
        faces.append((f["point"], n, body_at.get(tuple(f["point"]))))
        signs.append(sides.pop() if len(sides) == 1 else None)

    def write(guess):
        cmds = []
        for (p, n, body), s in zip(faces, signs):
            s = s or guess
            par = {"face": p, "translate": [_scaled(s * c, d) for c in n]}
            if body:
                par["body"] = body
            cmds.append({"command": "solid.transform_face", "params": par})
        return cmds
    if all(signs):
        return [write(1)]
    return [write(1), write(-1)]


def _offset_as_extrudes(step, ins, d, aimed):
    """The offset of flat faces as extrudes of the faces: positive distances go outward of
    the body, as an offset's, so the distance stays the same expression."""
    body_at = {}
    for c in aimed or []:
        for p in c["params"]["faces"]:
            body_at[tuple(p)] = c["params"]["body"]
    op = "join" if (step.get("distance") or {}).get("value_mm", 0) > 0 else "cut"
    cmds = []
    for it in ins["items"]:
        p = it["face"]["point"]
        par = {"face": p, "distance": d, "operation": op}
        body = body_at.get(tuple(p))
        if body:
            par.update(face_body=body, targets=[body])
        cmds.append({"command": "solid.extrude", "params": par})
    return cmds


def _offset_as_plane_cut(step, ins, d, aimed):
    """An offset that moves flat faces into the body, where the faces end the body along their
    normal, written as a split of the body at the plane they move to and the piece beyond it
    taken away. -> the commands, or None where that is not shown to be the same solid.

    Moving a flat face inward takes away only what lies between its plane and the plane it moves
    to. Where nothing of Fusion's body after the step lies beyond that plane, everything beyond
    it went, and nothing on the near side changed: the body cut at the plane is the same solid,
    however the faces around meet the moved face. That is read from Fusion's body after the step,
    so only for a normal along a world axis (its extent along the axis is the box's)."""
    dv = (step.get("distance") or {}).get("value_mm")
    if not isinstance(dv, (int, float)) or dv > -1e-9 or not aimed or len(aimed) != 1:
        return None
    body = aimed[0]["params"].get("body")
    items = ins["items"]
    f0 = items[0]["face"]
    fusion_body = f0.get("body")
    k = lvl = None
    for it in items:
        f = it["face"]
        sf = f.get("surface") or {}
        n, p = sf.get("normal"), f.get("point")
        if sf.get("type") != "Plane" or not n or not p or f.get("body") != fusion_body:
            return None
        ln = sum(c * c for c in n) ** 0.5
        axis = [j for j in range(3) if abs(abs(n[j]) / ln - 1) < 1e-9]
        if not axis or (k is not None and axis[0] != k):
            return None
        k = axis[0]
        if lvl is None:
            lvl = p[k]
        elif abs(p[k] - lvl) > 1e-6:
            return None
    after = [b for b in step.get("bodies_after") or []
             if b.get("name") == fusion_body and b.get("solid") is not False]
    if not body or len(after) != 1 or not after[0].get("bbox_mm"):
        return None
    lo, hi = after[0]["bbox_mm"]
    if abs(hi[k] - (lvl + dv)) <= 1e-3:
        out = 1      # the faces were the body's end on the axis's plus side
    elif abs(lo[k] - (lvl - dv)) <= 1e-3:
        out = -1
    else:
        return None
    origin = [round(c, 9) for c in f0["point"]]
    origin[k] = "{} mm + {}".format(repr(round(lvl, 9)), _scaled(out, d))
    normal = [0, 0, 0]
    normal[k] = -out     # the piece on the side the normal points to keeps the body's name
    off = "{} offset cut-off".format(body)
    return [{"command": "solid.split_body", "params": {
                "body": body, "plane": {"origin": origin, "normal": normal}, "body_name": off}},
            {"command": "solid.remove", "params": {"bodies": [off]}}]


# ---------------------------------------------------------------------------
# Crosslink 2026-11-15: features that need the schema 18 extras (`x`) and body names
# ---------------------------------------------------------------------------

def _x(step):
    x = step.get("x")
    if not x:
        raise Skip("timeline has no feature data for this step (extracted before schema 18)")
    return x


def _unwrap(v):
    """A parameter record -> its expression; a point/vector record -> its numbers."""
    if isinstance(v, dict):
        k = v.get("_")
        if k == "parameter":
            return fusion_units(v.get("expression"))
        if k in ("point", "vertex", "construction_point"):
            return v.get("mm")
        if k == "vector":
            return v.get("v")
    return v


def _body_names(v):
    """Fusion body names out of a described body, list of bodies, or collection record."""
    if v is None:
        return []
    if isinstance(v, dict) and v.get("_") == "body":
        return [v["body"].get("name")]
    if isinstance(v, dict) and v.get("_") == "list":
        if v.get("count", 0) > len(v.get("items") or []):
            raise Skip("selection of {} entities is larger than what was recorded".format(v["count"]))
        out = []
        for it in v.get("items") or []:
            if not (isinstance(it, dict) and it.get("_") == "body"):
                raise Skip("selection holds {} rather than bodies".format(
                    (it or {}).get("_") or (it or {}).get("type") if isinstance(it, dict) else it))
            out.append(it["body"].get("name"))
        return out
    raise Skip("no bodies recorded")


def sc_body(name, ctx):
    """The rebuild's name for a Fusion body (matched by extent and volume after each step)."""
    got = (ctx.get("names") or {}).get(name)
    if not got:
        raise Skip("body {} has no counterpart in the rebuild".format(name))
    return got


def sc_bodies(name, ctx):
    """All rebuilt bodies that make up one Fusion body (several when it is separate lumps)."""
    first = sc_body(name, ctx)
    return (ctx.get("groups") or {}).get(name) or [first]


TARGETABLE = ("solid.extrude", "solid.cylinder", "solid.box", "solid.sphere", "solid.torus",
              "solid.revolve", "solid.sweep", "solid.loft", "solid.cone")


def _with_targets(step, made, ctx):
    """The step's commands with the bodies Fusion changed named as the join's or cut's targets,
    or None. Without targets SolidCraft joins a piece that touches nothing into a new body, and
    cuts and joins only reach bodies of the active component (a body inserted from a Fusion state
    sits in a component of its own); Fusion joins such a piece into its body as a separate lump
    and cuts the body wherever it is."""
    at = [i for i, c in enumerate(made) if c.get("command") in TARGETABLE]
    if len(at) != 1:
        return None
    c = made[at[0]]
    p = c.get("params") or {}
    if str(p.get("operation") or "").lower() not in ("join", "cut", "intersect") or any(
            k in p for k in ("targets", "participants", "face", "all_bodies_touched")):
        return None
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return None
    before = [b for b in ctx.get("fusion_bodies") or [] if b.get("name")]
    after = [b for b in after if b.get("name") and b.get("solid") is not False]
    bn, an = [b["name"] for b in before], [b["name"] for b in after]

    def differ(v, w):
        return abs(v - w) > max(1e-6, 1e-9 * abs(w))

    # 19 Dec: only the names of the bodies the step changes must be unique. An assembly repeats
    # names across its components (a linked part's "Body1" in each copy); all names had to be
    # unique, so in a design of 2,400 bodies no join got its targets, and a join into a body
    # that came in from Fusion's state was left a body of its own beside it. A repeated name
    # whose bodies the step changed or took away cannot be told apart: no targets, as before.
    cb, ca = collections.Counter(bn), collections.Counter(an)
    rep = {n for n in cb if cb[n] > 1} | {n for n in ca if ca[n] > 1}
    if rep:
        vb, va = {}, {}
        for lst, into in ((before, vb), (after, va)):
            for b in lst:
                if b["name"] in rep:
                    into.setdefault(b["name"], []).append(b.get("volume_mm3") or 0.0)
        for n in rep:
            x, y = sorted(vb.get(n) or []), sorted(va.get(n) or [])
            if len(x) != len(y) or any(differ(v, w) for v, w in zip(y, x)):
                return None              # a repeated name among the bodies the step changed
    # A body that is gone after a join was joined into another one (Fusion joins every body the
    # extrude reaches; SolidCraft only its targets, or for an extrude of a face only that face's
    # body); after a cut it was cut away. It is a target too.
    an_set = set(an)
    gone = [n for n in bn if n not in an_set]
    if ("faces" in p or "face_body" in p) and not gone:
        return None                      # a face's own body is the default target already
    old = {b["name"]: b.get("volume_mm3") or 0.0 for b in before if b["name"] not in rep}
    changed = [b["name"] for b in after if b["name"] in old and
               differ(b.get("volume_mm3") or 0.0, old[b["name"]])]
    if not changed and not gone:
        return None
    changed += gone
    try:
        names = [x for n in changed for x in sc_bodies(n, ctx)]
    except Skip:
        return None
    new = [dict(x) for x in made]
    new[at[0]] = dict(c, params=dict(p, targets=names))
    return new


def _new_or_join(step, ctx):
    """Did this step add a body, or grow/cut an existing one? Fusion's primitives do not say."""
    before = ctx.get("fusion_bodies") or []
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return "new"
    # Counted as the bodies before are (ctx["fusion_bodies"]): solids only. A linked design's
    # surface bodies stand in every list after a step and made a cut or join read as "new".
    after = [b for b in after if b.get("solid") is not False]
    if len(after) > len(before):
        return "new"
    vb = sum(b.get("volume_mm3") or 0 for b in before)
    va = sum(b.get("volume_mm3") or 0 for b in after)
    return "join" if va >= vb else "cut"


AXES = ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0])


def _box_from_faces(step, ctx, op):
    """Corner and size of a box primitive, read from the faces it left.

    A joined box keeps only the faces outside the body it joins, and a face that lies in one plane
    with a face of that body is merged into it (it reaches beyond the box). A cut box keeps only
    the faces inside the body. Across an axis with a face at both ends, those faces are the ends.
    An end without a face: for a join it is where the box's other faces end first (the merged ones
    reach further); for a cut, where they end last, and where the box left one face only across
    that axis, the body it cut lost what lay beyond it up to where that body reached before."""
    x = _x(step)
    recs = x.get("faces") or []
    if not recs or len(recs) != x.get("face_count"):
        raise Skip("box faces were not all recorded")
    if any(f["surface"].get("type") != "Plane" for f in recs):
        raise Skip("box made faces that are not planes")
    pos, ext = [[], [], []], [[], [], []]
    for f in recs:
        n, bb = f["surface"].get("normal") or [], f.get("bbox_mm")
        if not bb or len(n) != 3:
            raise Skip("box face has no extent recorded")
        k = max(range(3), key=lambda i: abs(n[i]))
        if abs(abs(n[k]) - 1.0) > 1e-9:
            raise Skip("box is turned against the world axes")
        v = f["surface"]["origin"][k]
        if not any(abs(v - p) < 1e-6 for p in pos[k]):
            pos[k].append(v)
        for i in range(3):
            if i != k:
                ext[i].append((bb[0][i], bb[1][i]))
    lo, hi = [None] * 3, [None] * 3
    before = {b.get("name"): b for b in ctx.get("fusion_bodies") or [] if b.get("name")}
    after = [b for b in step.get("bodies_after") or [] if b.get("solid") is not False]
    changed = [(before[b["name"]], b) for b in after if b.get("name") in before and
               abs((b.get("volume_mm3") or 0) - (before[b["name"]].get("volume_mm3") or 0)) > 1e-6]
    for k in range(3):
        if len(pos[k]) > 2:
            raise Skip("box faces lie in more than two planes across one axis")
        if len(pos[k]) == 2:
            lo[k], hi[k] = min(pos[k]), max(pos[k])
            continue
        if not ext[k]:
            if op != "cut" or len(pos[k]) != 1 or not changed:
                raise Skip("box extent cannot be read from its faces")
            p = pos[k][0]
            # the side the cut body lost: its extent shrank there
            lost_hi = [b0["bbox_mm"][1][k] for b0, b1 in changed
                       if b0.get("bbox_mm") and b1.get("bbox_mm") and
                       b1["bbox_mm"][1][k] < b0["bbox_mm"][1][k] - 1e-6 and abs(b1["bbox_mm"][1][k] - p) < 1e-6]
            lost_lo = [b0["bbox_mm"][0][k] for b0, b1 in changed
                       if b0.get("bbox_mm") and b1.get("bbox_mm") and
                       b1["bbox_mm"][0][k] > b0["bbox_mm"][0][k] + 1e-6 and abs(b1["bbox_mm"][0][k] - p) < 1e-6]
            if bool(lost_hi) == bool(lost_lo):
                raise Skip("box extent cannot be read from its faces")
            lo[k], hi[k] = (p, max(lost_hi)) if lost_hi else (min(lost_lo), p)
            continue
        lows, highs = [e[0] for e in ext[k]], [e[1] for e in ext[k]]
        if op == "cut":
            a, b = min(lows), max(highs)
        else:
            a, b = max(lows), min(highs)
        if pos[k]:
            p = pos[k][0]
            if abs(p - a) < 1e-6 or abs(p - min(lows)) < 1e-6:
                a = p
            elif abs(p - b) < 1e-6 or abs(p - max(highs)) < 1e-6:
                b = p
            else:
                raise Skip("box face lies off the extent of its other faces")
        lo[k], hi[k] = a, b
    if any(hi[k] - lo[k] < 1e-9 for k in range(3)):
        raise Skip("box has no extent across an axis")
    return lo, hi


def emit_box(step, out, ctx):
    try:
        return _read_primitive(step, out, ctx, _emit_box_old, _box_command)
    except Skip as e:
        if "turned" not in str(e):
            raise
        turned = _turned_box(step, ctx)
        if not turned:
            raise
        out.extend(turned[0])
        return turned[1]


def _turned_box(step, ctx):
    """A new box turned against the world axes, whole (its six faces): SolidCraft's box stands
    along the world axes, so it is made at the origin and moved into place (turned about its
    centre). -> (commands, detail) or None"""
    x = _x(step)
    recs = x.get("faces") or []
    if len(recs) != 6 or x.get("face_count") != 6 or _new_or_join(step, ctx) != "new" or \
            any(f["surface"].get("type") != "Plane" or not f["surface"].get("normal") for f in recs):
        return None
    axes, spans = [], []
    for f in recs:
        n, o = _unit(f["surface"]["normal"]), f["surface"]["origin"]
        if not n:
            return None
        for i, a in enumerate(axes):
            if abs(abs(_dot(a, n)) - 1.0) <= 1e-9:
                spans[i].append(_dot(o, a))
                break
        else:
            axes.append(n)
            spans.append([_dot(o, n)])
    if len(axes) != 3 or any(len(s) != 2 for s in spans) or \
            any(abs(_dot(axes[i], axes[j])) > 1e-9 for i in range(3) for j in range(i + 1, 3)):
        return None
    u, v = axes[0], axes[1]
    w = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    if _dot(w, axes[2]) < 0:
        spans[2] = [-s for s in spans[2]]
    size = [round(abs(s[1] - s[0]), 9) for s in spans]
    if min(size) < 1e-9:
        return None
    mid = [(s[0] + s[1]) / 2 for s in spans]
    c = [mid[0] * u[k] + mid[1] * v[k] + mid[2] * w[k] for k in range(3)]
    _too_small(step, ctx, size[0] * size[1] * size[2], "box")
    body = "{} box".format(step.get("name") or "turned")
    m = []
    for k in range(3):
        m += [round(u[k], 12), round(v[k], 12), round(w[k], 12), round(c[k], 9)]
    cmds = [{"command": "solid.box", "params": {
                "length": "{} mm".format(size[0]), "width": "{} mm".format(size[1]),
                "height": "{} mm".format(size[2]), "center": [0.0, 0.0, 0.0],
                "operation": "new", "body_name": body}},
            {"command": "solid.move", "params": {"bodies": [body], "matrix": m + [0.0, 0.0, 0.0, 1.0]}}]
    return cmds, {"size_mm": size, "operation": "new", "turned": True}


def _box_command(step, ctx):
    op = _new_or_join(step, ctx)
    lo, hi = _box_from_faces(step, ctx, op)
    size = [round(hi[k] - lo[k], 9) for k in range(3)]
    _too_small(step, ctx, size[0] * size[1] * size[2], "box")
    return {"command": "solid.box", "params": {
        "length": "{} mm".format(size[0]), "width": "{} mm".format(size[1]),
        "height": "{} mm".format(size[2]), "corner": [round(v, 9) for v in lo],
        "operation": op}}, {"size_mm": size, "operation": op}


def _read_primitive(step, out, ctx, emit_old, read_new):
    """The primitive as read from its faces now; where that reading differs from the one
    before, the one before stays as the fallback, and where nothing can be read now, it is used."""
    old, old_detail = [], None
    try:
        old_detail = emit_old(step, old, ctx)
    except Skip:
        old = None
    try:
        cmd, detail = read_new(step, ctx)
    except Skip:
        if old is None:
            raise
        out.extend(old)
        return old_detail
    return _primitive_out(step, ctx, out, cmd, old, detail)


def _emit_box_old(step, out, ctx):
    x = _x(step)
    planes = [f["surface"] for f in x.get("faces") or [] if f["surface"].get("type") == "Plane"]
    if len(planes) != len(x.get("faces") or []) or x.get("face_count") not in (5, 6) or \
            len(planes) != x.get("face_count"):
        raise Skip("box faces are not the 5 or 6 planes of a plain box")
    lo, hi = [None] * 3, [None] * 3
    for pl in planes:
        n = pl["normal"]
        k = max(range(3), key=lambda i: abs(n[i]))
        if abs(abs(n[k]) - 1.0) > 1e-9:
            raise Skip("box is turned against the world axes")
        v = pl["origin"][k]
        lo[k] = v if lo[k] is None else min(lo[k], v)
        hi[k] = v if hi[k] is None else max(hi[k], v)
    op = _new_or_join(step, ctx)
    if any(a is None for a in lo) or any(hi[k] - lo[k] < 1e-9 for k in range(3)):
        # a joined box loses the face it shares; the body it made tells the rest only when new
        bodies = x.get("bodies") or []
        if op != "new" or len(bodies) != 1 or not bodies[0].get("bbox_mm"):
            raise Skip("box extent cannot be read from its faces")
        lo, hi = bodies[0]["bbox_mm"]
    size = [round(hi[k] - lo[k], 9) for k in range(3)]
    out.append({"command": "solid.box", "params": {
        "length": "{} mm".format(size[0]), "width": "{} mm".format(size[1]),
        "height": "{} mm".format(size[2]), "corner": [round(v, 9) for v in lo],
        "operation": op}})
    return {"size_mm": size, "operation": op}


def _unit(v):
    ln = sum(c * c for c in v) ** 0.5
    return [c / ln for c in v] if ln > 1e-12 else None


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b))


def _cylinder_from_faces(x):
    """Radius, axis and the stretch along it of a cylinder primitive, read from the faces it left.

    Fusion records no size for a primitive, only the faces it made. A cut or join leaves only part
    of them: a wall split where a body runs across it, no cap where the cylinder runs out of the
    body it cuts or into the body it joins, a cap merged into a body's face. The cylinder is the
    smallest one that holds every wall piece and every cap; a stretch where Fusion left no face is
    where the cylinder lies in (join) or outside (cut) the body, so it changes nothing there.
    Returns (origin, axis, radius, t0, t1) with the cylinder from origin + t0 * axis to t1."""
    recs = x.get("faces") or []
    if not recs or len(recs) != x.get("face_count"):
        raise Skip("cylinder faces were not all recorded")
    walls = [f for f in recs if f["surface"].get("type") == "Cylinder"]
    planes = [f for f in recs if f["surface"].get("type") == "Plane"]
    if len(walls) + len(planes) != len(recs):
        raise Skip("cylinder made faces that are neither its wall nor its caps")
    if walls:
        s0 = walls[0]["surface"]
        o, a, r = s0["origin"], _unit(s0["axis"]), s0["radius_mm"]
        for w in walls[1:]:
            s = w["surface"]
            d = [p - q for p, q in zip(s["origin"], o)]
            off = [d[k] - _dot(d, a) * a[k] for k in range(3)]
            if abs(s["radius_mm"] - r) > 1e-6 or abs(abs(_dot(_unit(s["axis"]), a)) - 1.0) > 1e-9 \
                    or _dot(off, off) ** 0.5 > 1e-6:
                raise Skip("cylinder walls of more than one cylinder")
    else:
        # No wall left (a short pin joined between two faces): a cap that is a whole disc
        # gives the radius and the axis.
        o = a = r = None
        for pl in planes:
            n, bb = _unit(pl["surface"].get("normal") or []), pl.get("bbox_mm")
            if not n or not bb or not pl.get("area_mm2"):
                continue
            rr = (pl["area_mm2"] / math.pi) ** 0.5
            # a disc of radius rr facing n spans 2 rr sqrt(1 - n_k^2) along each world axis
            if all(abs((bb[1][k] - bb[0][k]) - 2 * rr * (1 - n[k] ** 2) ** 0.5) <= 1e-4 * max(1.0, rr)
                   for k in range(3)):
                o, a, r = [(bb[0][k] + bb[1][k]) / 2 for k in range(3)], n, rr
                break
        if o is None:
            raise Skip("cylinder left no wall and no whole cap")
    if r is None or r < 1e-9 or a is None:
        raise Skip("cylinder has no radius")
    ts, flat = [], []
    for w in walls:
        bb = w.get("bbox_mm")
        if not bb:
            raise Skip("cylinder wall has no extent recorded")
        k = max(range(3), key=lambda i: abs(a[i]))
        sk = (1.0 - a[k] ** 2) ** 0.5
        # Along a world axis the wall's extent is its stretch. Turned, a wall piece that is
        # whole around reaches r sqrt(1 - a_k^2) further than its end circles do.
        lo, hi = bb[0][k] - o[k], bb[1][k] - o[k]
        if sk > 1e-9:
            lo, hi = lo + r * sk, hi - r * sk
        t = sorted([lo / a[k], hi / a[k]])
        if sk > 1e-9 and abs(w.get("area_mm2", 0) - 2 * math.pi * r * (t[1] - t[0])) > \
                1e-4 * max(1.0, w.get("area_mm2", 0)):
            raise Skip("turned cylinder wall is not whole around")
        ts += t
    for pl in planes:
        n = _unit(pl["surface"].get("normal") or [])
        if not n or abs(abs(_dot(n, a)) - 1.0) > 1e-9:
            raise Skip("cylinder face is a plane across its axis")
        t = _dot([p - q for p, q in zip(pl["surface"]["origin"], o)], a)
        bb = pl.get("bbox_mm")
        # a cap lies within the cylinder's disc; a plane wider than that is a face of the body
        # the cylinder ends on (it was merged into it)
        ctr = [(bb[0][k] + bb[1][k]) / 2 for k in range(3)] if bb else None
        if ctr is not None:
            d = [p - q for p, q in zip(ctr, o)]
            d = [d[k] - _dot(d, a) * a[k] for k in range(3)]
        cap = ctr is not None and _dot(d, d) ** 0.5 <= r + 1e-6 and all(
            (bb[1][k] - bb[0][k]) <= 2 * r * (1 - a[k] ** 2) ** 0.5 + 1e-6 for k in range(3))
        (ts if cap else flat).append(t)
    if not walls:
        ts += flat                       # without a wall, the face it ends on is the other end
    if len(ts) < 2 or max(ts) - min(ts) < 1e-9:
        raise Skip("cylinder has no height")
    return o, a, r, min(ts), max(ts)


def emit_cylinder(step, out, ctx):
    return _read_primitive(step, out, ctx, _emit_cylinder_old, _cylinder_command)


def _cylinder_own_faces(x):
    """The faces of a cylinder primitive among those Fusion lists for it, where they are mixed
    with others: a join that merges two bodies lists the faces of the bodies it merged too (cones,
    walls of other radii, their end faces). Its own are the walls of one radius and axis, with
    the planes across that axis within the stretch those walls span (caps or the faces they meet).
    -> [x with only those faces], walls of the larger radius first"""
    recs = x.get("faces") or []
    if not recs or len(recs) != x.get("face_count"):
        return []
    groups = []
    for f in recs:
        s = f["surface"]
        if s.get("type") != "Cylinder" or not s.get("axis") or not s.get("radius_mm"):
            continue
        a = _unit(s["axis"])
        for g in groups:
            g0 = g[0]["surface"]
            ga = _unit(g0["axis"])
            d = [p - q for p, q in zip(s["origin"], g0["origin"])]
            off = [d[k] - _dot(d, ga) * ga[k] for k in range(3)]
            if abs(s["radius_mm"] - g0["radius_mm"]) <= 1e-6 and abs(abs(_dot(a, ga)) - 1.0) <= 1e-9 \
                    and _dot(off, off) ** 0.5 <= 1e-6:
                g.append(f)
                break
        else:
            groups.append([f])
    if len(groups) < 2 and all(f["surface"].get("type") in ("Cylinder", "Plane") for f in recs):
        return []                         # nothing mixed in: the reading as it is
    out = []
    for g in sorted(groups, key=lambda g: -g[0]["surface"]["radius_mm"]):
        s0 = g[0]["surface"]
        o, a = s0["origin"], _unit(s0["axis"])
        if any(not w.get("bbox_mm") for w in g):
            continue
        k = max(range(3), key=lambda i: abs(a[i]))
        if abs(abs(a[k]) - 1.0) > 1e-9:
            continue                      # turned: the walls' stretch is not their extent
        ts = [(w["bbox_mm"][j][k] - o[k]) * a[k] for w in g for j in range(2)]
        lo, hi = min(ts), max(ts)
        caps = []
        for f in recs:
            n = _unit(f["surface"].get("normal") or []) if f["surface"].get("type") == "Plane" else None
            if not n or abs(abs(_dot(n, a)) - 1.0) > 1e-9:
                continue
            t = _dot([p - q for p, q in zip(f["surface"]["origin"], o)], a)
            if lo - 1e-6 <= t <= hi + 1e-6:
                caps.append(f)
        out.append(dict(x, faces=g + caps, face_count=len(g) + len(caps)))
    return out


def _cylinder_command(step, ctx):
    try:
        o, a, r, t0, t1 = _cylinder_from_faces(_x(step))
    except Skip as e:
        # Faces of other bodies mixed in (a join that merged them): read the cylinder from its
        # own faces. The reading as it is stays the first; the step is checked against Fusion.
        for sub in _cylinder_own_faces(_x(step)):
            try:
                o, a, r, t0, t1 = _cylinder_from_faces(sub)
                _too_small(step, ctx, math.pi * r * r * (t1 - t0), "cylinder")
                break
            except Skip:
                continue
        else:
            raise e
    height = t1 - t0
    base = [round(o[k] + t0 * a[k], 9) for k in range(3)]
    op = _new_or_join(step, ctx)
    _too_small(step, ctx, math.pi * r * r * height, "cylinder")
    cmd = {"command": "solid.cylinder", "params": {
        "radius": "{} mm".format(round(r, 9)), "height": "{} mm".format(round(height, 9)),
        "base": base, "axis": [round(v, 9) for v in a], "operation": op}}
    return cmd, {"radius_mm": round(r, 9), "height_mm": round(height, 9), "operation": op}


def _volume_change(step, ctx):
    """The volume Fusion added (+) or removed (-) at this step, when the same bodies stand
    before and after it; else None."""
    before = [b for b in ctx.get("fusion_bodies") or []]
    after = [b for b in step.get("bodies_after") or [] if b.get("solid") is not False] \
        if isinstance(step.get("bodies_after"), list) else None
    if not after or not before:
        return None
    bn, an = [b.get("name") for b in before], [b.get("name") for b in after]
    if None in bn or len(set(bn)) != len(bn) or sorted(bn) != sorted(an):
        return None
    return sum(b.get("volume_mm3") or 0 for b in after) - sum(b.get("volume_mm3") or 0 for b in before)


def _boxes_overlap(boxes):
    """Do two of these extents overlap with some volume (not only touch)?"""
    boxes = [b for b in boxes if b]
    return any(all(min(p[1][k], q[1][k]) - max(p[0][k], q[0][k]) > 1e-6 for k in range(3))
               for i, p in enumerate(boxes) for q in boxes[i + 1:])


def _too_small(step, ctx, volume, what):
    """A primitive cannot add or remove more than its own volume: a reading that would have to
    is wrong."""
    dv = _volume_change(step, ctx)
    if dv is not None and abs(dv) > volume * (1 + 1e-6) + 1e-6:
        # Bodies that overlap each other (each standing in the other's space) both lose what a
        # cut takes from the space they share: their sum counts it twice. Then each body's own
        # change is what the primitive bounds.
        before = {b.get("name"): b for b in ctx.get("fusion_bodies") or []}
        changed = [(before[b.get("name")], b) for b in step.get("bodies_after") or []
                   if b.get("name") in before and abs((b.get("volume_mm3") or 0.0)
                                                      - (before[b["name"]].get("volume_mm3") or 0.0)) > 1e-6]
        if _boxes_overlap([b0.get("bbox_mm") for b0, _ in changed]):
            dv = max(((b1.get("volume_mm3") or 0.0) - (b0.get("volume_mm3") or 0.0)
                      for b0, b1 in changed), key=abs)
    if dv is not None and abs(dv) > volume * (1 + 1e-6) + 1e-6:
        raise Skip("{} read from its faces ({:.3f} mm3) is smaller than the {:.3f} mm3 Fusion "
                   "{}".format(what, volume, abs(dv), "added" if dv > 0 else "removed"))


def _primitive_out(step, ctx, out, cmd, old, detail):
    """Write a primitive read from its faces. Where the reading before (`old`) differs, it stays
    as the fallback, each aimed at the bodies Fusion changed where it can be (the step loop does
    that by itself only for a step without a fallback)."""
    if old and not _same_command(old[0], cmd):
        detail["fallback"] = _with_targets(step, old, ctx) or old
        aimed = _with_targets(step, [cmd], ctx)
        if aimed:
            detail["targets_from_fusion"] = len(aimed[0]["params"]["targets"])
        out.extend(aimed or [cmd])
    else:
        out.append(cmd)
    return detail


def _same_command(c1, c2):
    if c1.get("command") != c2.get("command"):
        return False
    p, q = c1["params"], c2["params"]
    if set(p) != set(q):
        return False
    for k in p:
        u, v = p[k], q[k]
        if isinstance(u, list):
            if len(u) != len(v) or any(abs(a - b) > 1e-6 for a, b in zip(u, v)):
                return False
        elif isinstance(u, str) and u.endswith(" mm") and isinstance(v, str) and v.endswith(" mm"):
            if abs(float(u.split()[0]) - float(v.split()[0])) > 1e-6:
                return False
        elif u != v:
            return False
    return True


def _emit_cylinder_old(step, out, ctx):
    x = _x(step)
    faces = [f["surface"] for f in x.get("faces") or []]
    cyl = [f for f in faces if f.get("type") == "Cylinder"]
    planes = [f for f in faces if f.get("type") == "Plane"]
    if len(cyl) != 1 or len(faces) != x.get("face_count"):
        raise Skip("cylinder faces are not one wall with its caps")
    o, a, r = cyl[0]["origin"], cyl[0]["axis"], cyl[0]["radius_mm"]
    if len(planes) == 2 and x.get("face_count") == 3:
        t = sorted(sum((pl["origin"][k] - o[k]) * a[k] for k in range(3)) for pl in planes)
    else:
        # Joined to another body, a cap is swallowed. The wall still spans the full height
        # when the cylinder stands along a world axis: read it from the wall's own extent.
        k = max(range(3), key=lambda i: abs(a[i]))
        wall = next((f for f in x.get("faces") or [] if f["surface"].get("type") == "Cylinder"), {})
        bb = wall.get("bbox_mm")
        if abs(abs(a[k]) - 1.0) > 1e-9 or not bb:
            raise Skip("joined cylinder is turned against the world axes")
        t = sorted([(bb[0][k] - o[k]) * a[k], (bb[1][k] - o[k]) * a[k]])
    height = t[1] - t[0]
    if height < 1e-9:
        raise Skip("cylinder has no height")
    base = [round(o[k] + t[0] * a[k], 9) for k in range(3)]
    op = _new_or_join(step, ctx)
    out.append({"command": "solid.cylinder", "params": {
        "radius": "{} mm".format(round(r, 9)), "height": "{} mm".format(round(height, 9)),
        "base": base, "axis": [round(v, 9) for v in a], "operation": op}})
    return {"radius_mm": r, "height_mm": round(height, 9), "operation": op}


def emit_sphere(step, out, ctx):
    x = _x(step)
    sph = [f["surface"] for f in x.get("faces") or [] if f["surface"].get("type") == "Sphere"]
    if len(sph) != 1 or not sph[0].get("origin") or not sph[0].get("radius_mm"):
        raise Skip("sphere face is not recorded")
    op = _new_or_join(step, ctx)
    out.append({"command": "solid.sphere", "params": {
        "radius": "{} mm".format(round(sph[0]["radius_mm"], 9)),
        "center": [round(v, 9) for v in sph[0]["origin"]], "operation": op}})
    return {"radius_mm": sph[0]["radius_mm"], "operation": op}


def emit_torus(step, out, ctx):
    """A torus primitive. Fusion records no size for it, only its faces: the torus face gives
    centre, axis and both radii. Only a torus left whole is read (pieces of one cut by a body
    would need their extent around the axis)."""
    x = _x(step)
    recs = x.get("faces") or []
    if len(recs) != 1 or x.get("face_count") != 1 or recs[0]["surface"].get("type") != "Torus":
        raise Skip("torus faces are not one whole torus")
    t = recs[0]["surface"]
    big, small, a = t.get("major_radius_mm"), t.get("minor_radius_mm"), _unit(t.get("axis") or [])
    if not big or not small or not a or not t.get("origin") or small >= big:
        raise Skip("torus radii or axis are not recorded")
    full = 4 * math.pi ** 2 * big * small
    if abs((recs[0].get("area_mm2") or 0) - full) > 1e-6 * full:
        raise Skip("torus face is not whole")
    op = _new_or_join(step, ctx)
    _too_small(step, ctx, 2 * math.pi ** 2 * big * small ** 2, "torus")
    out.append({"command": "solid.torus", "params": {
        "major": "{} mm".format(round(big, 9)), "minor": "{} mm".format(round(small, 9)),
        "center": [round(v, 9) for v in t["origin"]], "axis": [round(v, 12) for v in a],
        "operation": op}})
    return {"major_mm": big, "minor_mm": small, "operation": op}


def emit_occurrence(step, out, ctx):
    """Crosslink 2026-11-15 (evening): a component placed in the design.

    A new, empty component becomes a SolidCraft component of the same name. The features that
    follow are still built in the design's own space (Fusion's timeline does not say which
    component a feature belongs to, and all recorded geometry is in world coordinates); at the
    end of the script the bodies are moved into the components Fusion had them in.
    A component that arrives with bodies (pasted, inserted or linked from another design) has
    no recipe in this timeline and no exported state yet; one placed again is a copy of bodies
    the rebuild has (16 Dec, see _occurrence_copy).
    """
    comp = step.get("component")
    if not comp:
        raise Skip("component has no recorded name")
    after, before = step.get("bodies_after"), ctx.get("fusion_bodies") or []
    if isinstance(after, list):
        solid = [b for b in after if b.get("solid") is not False]
        if len(solid) != len(before):
            why = ""
            if len(solid) > len(before) and not step.get("referenced"):
                # 16 Dec: another occurrence of a component the design already has (copied and
                # pasted, or placed again): its bodies are copies of bodies it has.
                try:
                    return _occurrence_copy(step, before, _without_lost(solid), out, ctx)
                except Skip as e:
                    why = ": " + str(e)
            elif len(solid) > len(before) and LIBRARY.get("root"):
                # 20 Dec: a design linked in from the library, which this run migrates too
                try:
                    return _linked_insert(step, before, _without_lost(solid), out, ctx)
                except Skip as e:
                    why = ": " + str(e)
            raise Skip("component arrives with {} bodies and no recipe for them{}{}".format(
                len(solid) - len(before), " (linked design)" if step.get("referenced") else "", why))
    elif step.get("bodies") or step.get("referenced"):
        raise Skip("component arrives with bodies and no recipe for them")
    made = ctx.setdefault("components", set())
    if comp in made:
        return {"carried": True}
    out.append({"command": "component.create", "params": {"name": comp, "activate": False}})
    made.add(comp)
    return {"component": comp}


def _same_vol(a, b, rel=1e-6):
    va, vb = a.get("volume_mm3"), b.get("volume_mm3")
    return va is not None and vb is not None and abs(va - vb) <= rel * max(abs(va), abs(vb), 1.0)


def _placed(b):
    return all(isinstance(b.get(k), list) and len(b[k]) == 3 for k in ("center_of_mass", "pick"))


def _bodies_kept(before, after):
    """-> (Fusion's bodies after that did not stand before, indices of those before that are gone)
    A body stands as before with its component, name, volume, centre of mass and pick point."""
    pts = ("center_of_mass", "pick")
    left = list(range(len(before)))
    new = []
    for b in after:
        hit = next((i for i in left if before[i].get("name") == b.get("name")
                    and before[i].get("component") == b.get("component") and _same_vol(before[i], b)
                    and _placed(before[i]) and _placed(b)
                    and max(abs(before[i][k][j] - b[k][j]) for k in pts for j in range(3)) <= 1e-4), None)
        if hit is None:
            new.append(b)
        else:
            left.remove(hit)
    return new, left


def _occurrence_copy(step, before, after, out, ctx):
    """A new occurrence of a component whose bodies the design already has: each new body is a
    body Fusion had before (same component, name, faces and volume) carried by one rigid motion,
    the new placement against the one it was copied from. That motion is fitted to Fusion's
    bodies (centre of mass, a point on the body, the box); the turns tried are those between the
    component's recorded placements, those seen for it elsewhere, then the world axes'. The
    bodies are copied with `solid.move` and `copy`, so the copies follow what the rebuild does
    to their source before this step."""
    new, left = _bodies_kept(before, after)
    if left or not new:
        raise Skip("bodies that stood before changed at the same step")
    if not all(_placed(b) for b in new):
        raise Skip("a new body without its centre of mass")
    cands = []
    for b in new:
        c = [i for i, s in enumerate(before) if s.get("name") == b.get("name")
             and s.get("component") == b.get("component") and s.get("faces") == b.get("faces")
             and _same_vol(s, b) and _placed(s)]
        if not c:
            raise Skip("not copies of bodies the design has")
        cands.append(c)

    hit = _copy_at_step(step, before, new, cands)
    if hit is not None:
        found = [(-1, hit[0], hit[1])]
    else:
        found = _copy_fitted(step, before, new, cands, ctx)
    _ti, m, srcs = found[0]
    pairs = getattr(ctx.get("names"), "pairs", None)
    if not isinstance(pairs, list) or len(pairs) != len(before):
        raise Skip("the bodies before this step are not paired with the rebuild")
    bodies = []
    for k in range(len(new)):
        got = pairs[srcs[k]]
        if not got:
            raise Skip("body {} has no counterpart in the rebuild".format(before[srcs[k]].get("name")))
        bodies.extend(x for x in got if x not in bodies)
    out.append({"command": "solid.move", "params": {
        "bodies": bodies, "copy": True, "matrix": [round(v, 12) for v in _m_orthonormal(m)]}})
    detail = {"copied_bodies": len(new), "copy_of_occurrence": True}
    if hit is not None:
        detail["copy_placement"] = "recorded at the step"
    return detail


def _copy_at_step(step, before, new, cands):
    """20 Dec (schema 29): the motion of a copy from where Fusion had this occurrence and its
    component's others right after the step (`placement_at_step`): the new placement against
    each other one in turn, the first that carries every new body onto a body of the design
    (centre of mass, point, box). -> (matrix, {new index: source index}) or None

    22 Dec: also for an occurrence inside another one. The step's own `transform` is then its
    placement in its parent component, but the component's other placements are read from the
    design's top (`allOccurrencesByComponent`: full paths like "A:1+B:1+C:3", matrices in the
    design's space). The occurrence's own entry among them is the one path that ends in its
    name; that matrix and the others' give the motion in the design's space."""
    at = step.get("placement_at_step") if isinstance(step.get("placement_at_step"), dict) else {}
    mine, others = at.get("transform"), at.get("same_component")
    own = step.get("full_path") or ""
    if not (isinstance(mine, list) and len(mine) >= 12 and isinstance(others, dict)) or "+" in own:
        return None
    mine = _m_cm(mine, 10.0)
    nested = [p for p in others if "+" in p and p.endswith("+" + own)]
    if nested:
        w = others[nested[0]]
        if len(nested) != 1 or own in others or not (isinstance(w, list) and len(w) >= 12):
            return None
        own, mine = nested[0], _m_cm(w, 10.0)
    # (those at the top first, as before for an occurrence at the top)
    for path, w in sorted(others.items(), key=lambda pw: ("+" in pw[0], pw[0])):
        if path == own or not (isinstance(w, list) and len(w) >= 12):
            continue
        m = _m_mul(mine, _m_inv(_m_cm(w, 10.0)))
        if not _m_rigid(m):
            continue
        srcs, used = {}, set()
        for k, b in enumerate(new):
            s = next((i for i in cands[k] if i not in used and any(
                _same_place(f, m) for f in _rigid_fits([(before[i], b)], [m], turned_box=True))), None)
            if s is None:
                break
            srcs[k] = s
            used.add(s)
        if len(srcs) == len(new):
            return m, srcs
    return None


def _copy_fitted(step, before, new, cands, ctx):
    """The motion of a copy fitted to Fusion's bodies (see _occurrence_copy).
    -> [(turn index, matrix, {new index: source index})], exactly one"""
    # turns: between this placement and the component's other placements, then those seen
    # elsewhere for it, then the world axes'
    comp = step.get("component")
    worlds = (ctx.get("occ_worlds") or {}).get(comp) or {}
    mine = worlds.get(step.get("full_path"))
    likely = []
    if mine is not None:
        for p, w in sorted(worlds.items()):
            if p != step.get("full_path"):
                likely.append(_turn_of(_m_mul(mine, _m_inv(w))))
    seen = (ctx.get("occ_turns") or {}).get(comp) or []
    for rb in seen:
        for ra in seen:
            likely.append(_m_mul(rb, _m_inv(ra)))
    turns = []
    for t in likely + AXIS_TURNS:
        if _m_rigid(t) and not any(_same_place(t, u) for u in turns):
            turns.append(t)
    n_likely = sum(1 for t in turns if any(_same_place(t, u) for u in likely))

    # the motion: for the first new body each of its possible sources, then every other new
    # body must be carried onto by a source of its own
    order = sorted(range(len(new)), key=lambda k: len(cands[k]))
    found = []      # (turn index, matrix, sources)
    for ti, r in enumerate(turns):
        for s0 in cands[order[0]]:
            fits = _rigid_fits([(before[s0], new[order[0]])], [r])
            if not fits:
                continue
            m = fits[0]
            used, srcs = {s0}, {order[0]: s0}
            for k in order[1:]:
                s = next((i for i in cands[k] if i not in used and
                          any(_same_place(m, f) for f in _rigid_fits([(before[s0], new[order[0]]),
                                                                      (before[i], new[k])], [r]))), None)
                if s is None:
                    break
                used.add(s)
                srcs[k] = s
            if len(srcs) == len(new) and not any(_same_place(m, f[1]) for f in found):
                found.append((ti, m, srcs))
                break
    if len(found) != 1 and len(new) > 1:
        # turned by some other angle, or several turns fit one body: with several bodies their
        # centres and points fix the motion
        for s0 in cands[order[0]]:
            hit = _copy_by_points(before, new, cands, order, s0)
            if hit:
                found = [(-1, hit[0], hit[1])]
                break
    if not found:
        raise Skip("no one motion carries bodies the design has onto the new ones")
    if len(found) > 1:
        # a body that looks the same turned: a turn between the recorded placements decides
        found = [f for f in found if f[0] < n_likely]
        if len(found) != 1:
            raise Skip("several motions carry the bodies onto the new ones")
    return found


def _copy_by_points(before, new, cands, order, s0):
    """The motion that carries the source bodies onto the new ones by their centres of mass and
    points, the first new body coming from before[s0]; each other new body's source keeps its
    distances to that one. Three points not on one line fix it; every point must then land
    within 1e-3 mm. -> (matrix, {new index: source index}) or None"""
    def dist(p, q):
        return sum((p[k] - q[k]) ** 2 for k in range(3)) ** 0.5
    k0 = order[0]
    c0, n0 = before[s0]["center_of_mass"], new[k0]["center_of_mass"]
    srcs, used = {k0: s0}, {s0}
    for k in order[1:]:
        nb = new[k]
        hits = [i for i in cands[k] if i not in used
                and abs(dist(before[i]["center_of_mass"], c0) - dist(nb["center_of_mass"], n0)) <= 1e-3
                and abs(dist(before[i]["pick"], c0) - dist(nb["pick"], n0)) <= 1e-3]
        if len(hits) != 1:
            return None
        srcs[k] = hits[0]
        used.add(hits[0])
    a = [before[srcs[k]][key] for k in order for key in ("center_of_mass", "pick")]
    b = [new[k][key] for k in order for key in ("center_of_mass", "pick")]

    def frame(pts):
        p0 = pts[0]
        p1 = max(pts, key=lambda q: dist(q, p0))
        e1 = _unit([p1[k] - p0[k] for k in range(3)])
        if not e1 or dist(p1, p0) < 1.0:
            return None
        off = lambda q: [q[k] - p0[k] - _dot([q[j] - p0[j] for j in range(3)], e1) * e1[k] for k in range(3)]
        p2 = max(pts, key=lambda q: sum(v * v for v in off(q)))
        e2 = _unit(off(p2))
        if not e2 or sum(v * v for v in off(p2)) ** 0.5 < 1.0:
            return None
        e3 = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]]
        return pts.index(p1), pts.index(p2), (e1, e2, e3)
    fa = frame(a)
    if not fa:
        return None
    i1, i2, (a1, a2, a3) = fa
    # the new points' frame from the same points
    p0 = b[0]
    d1 = _unit([b[i1][k] - p0[k] for k in range(3)])
    if not d1:
        return None
    w = [b[i2][k] - p0[k] for k in range(3)]
    d2 = _unit([w[k] - _dot(w, d1) * d1[k] for k in range(3)])
    if not d2:
        return None
    d3 = [d1[1] * d2[2] - d1[2] * d2[1], d1[2] * d2[0] - d1[0] * d2[2], d1[0] * d2[1] - d1[1] * d2[0]]
    # R = D * A^T: carries a1, a2, a3 onto d1, d2, d3
    r = [sum(dv[i] * av[j] for dv, av in ((d1, a1), (d2, a2), (d3, a3))) for i in range(3) for j in range(3)]
    q = [sum(r[i * 3 + j] * a[0][j] for j in range(3)) for i in range(3)]
    m = r[0:3] + [p0[0] - q[0]] + r[3:6] + [p0[1] - q[1]] + r[6:9] + [p0[2] - q[2]] + [0.0, 0.0, 0.0, 1.0]
    if not _m_rigid(m) or any(dist(_m_pt(m, a[n]), b[n]) > 1e-3 for n in range(len(a))):
        return None
    return m, srcs


def _m_orthonormal(m):
    """The placement with its turn made exactly a rotation: a turn taken from Fusion's matrices,
    written with 9 digits, is off by about 1e-9, which `solid.move` refuses ("not rigid")."""
    r0, r1 = _unit(m[0:3]), m[4:7]
    d = _dot(r1, r0)
    r1 = _unit([r1[k] - d * r0[k] for k in range(3)])
    r2 = [r0[1] * r1[2] - r0[2] * r1[1], r0[2] * r1[0] - r0[0] * r1[2], r0[0] * r1[1] - r0[1] * r1[0]]
    return r0 + [m[3]] + r1 + [m[7]] + r2 + [m[11], 0.0, 0.0, 0.0, 1.0]


def occurrence_worlds(doc):
    """-> {component: {full path: its last recorded placement in the design (4x4, mm)}}"""
    tl = doc.get("timeline") or []
    by_path = {s["full_path"]: s for s in tl if s.get("entity") == "Occurrence" and s.get("full_path")}
    out = {}
    for path, s in by_path.items():
        parts = path.split("+")
        m = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
        for k in range(len(parts)):
            r = by_path.get("+".join(parts[:k + 1])) or (by_path.get(parts[k]) if k else None)
            t = (r or {}).get("transform")
            if not t or len(t) < 12:
                m = None
                break
            m = _m_mul(m, _m_cm(t, 10.0))
        if m is not None and _m_rigid(m) and s.get("component"):
            out.setdefault(s["component"], {})[path] = m
    return out


# ---------------------------------------------------------------------------
# Crosslink 20 Dec: linked designs
# ---------------------------------------------------------------------------
# A component linked in from another Fusion design (Insert into Current Design) arrives in the
# timeline as one Occurrence step with all of that design's bodies and no recipe for them: the
# recipe is the other design's own timeline. When the run migrates that design too (it is in
# the library), its SolidCraft file is linked in the same way, with `component.insert_design`,
# and placed where Fusion had the occurrence at that step. The step is checked against Fusion's
# bodies like every other; where it does not match, the step is frozen as before.
# The linked design is found by the id and version a read of schema 29 records (`link`), and in
# older files by its name, which is the component's name; the bodies it has must be the bodies
# Fusion placed. The placement is the one a read of schema 29 records at the step
# (`placement_at_step`), else the motion that carries the linked design's bodies onto Fusion's,
# fitted as for a pasted copy; where several fit, only Fusion's last placement of the occurrence
# is taken, and none if it is not among them.
LIBRARY = {"root": None, "index": None, "built": {}, "docs": {}}
LINK_WAYS = 3          # placements tried per linked step


def library_index(root=None):
    """{"by_id": {design id: stem}, "by_name": {design name: [stems]}, "version": {stem: version}}
    of every timeline under the library's root (read from the top of each file only)."""
    root = root or LIBRARY.get("root")
    if LIBRARY.get("index") is not None and LIBRARY["index"].get("_root") == root:
        return LIBRARY["index"]
    idx = {"_root": root, "by_id": {}, "by_name": {}, "version": {}}
    # glob, not os.walk: a caller may narrow os.walk to the designs it runs (see main)
    for path in sorted(glob.glob(os.path.join(glob.escape(root), "**", "*.timeline.json"), recursive=True)):
        try:
            with open(path, encoding="utf-8") as fh:
                head = fh.read(16384)
        except OSError:
            continue
        stem = os.path.relpath(path, root).replace("\\", "/")[: -len(".timeline.json")]
        got = {}
        for key in ("name", "id"):
            m = re.search(r'"{}":\s*("(?:[^"\\]|\\.)*")'.format(key), head)
            if m:
                try:
                    got[key] = json.loads(m.group(1))
                except ValueError:
                    pass
        m = re.search(r'"version":\s*(\d+)', head)
        if got.get("id"):
            idx["by_id"][got["id"]] = stem
        if got.get("name"):
            idx["by_name"].setdefault(got["name"], []).append(stem)
        if m:
            idx["version"][stem] = int(m.group(1))
    LIBRARY["index"] = idx
    return idx


def linked_source(step, own=None):
    """The library stem of the design a linked occurrence comes from. Skip if it is not there."""
    idx = library_index()
    link = step.get("link") if isinstance(step.get("link"), dict) else {}
    if link.get("id"):
        stem = idx["by_id"].get(link["id"])
        if stem is None:
            raise Skip("the linked design is not in the library")
    else:
        stems = idx["by_name"].get(step.get("component")) or []
        if len(stems) != 1:
            raise Skip("no design of the library has the linked component's name" if not stems
                       else "{} designs of the library have the linked component's name".format(len(stems)))
        stem = stems[0]
    if stem == own:
        raise Skip("the design links itself")
    return stem


def linked_sources_of(path, root):
    """Stems of the designs a timeline file links in (empty when it links none)."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        if not re.search(r'"referenced":\s*true', raw):
            return []
        doc = json.loads(raw)
    except (OSError, ValueError):
        return []
    own = os.path.relpath(path, root).replace("\\", "/")[: -len(".timeline.json")]
    out = []
    for s in doc.get("timeline") or []:
        if s.get("entity") == "Occurrence" and s.get("referenced") and not s.get("suppressed"):
            try:
                stem = linked_source(s, own)
            except Skip:
                continue
            if stem not in out:
                out.append(stem)
    return out


def register_built(stem, report, outdir):
    """Note a migrated design's SolidCraft file for the designs that link it."""
    sc = os.path.join(outdir, stem + ".sc")
    geo = os.path.join(outdir, stem + ".geometry.sc")
    gs = report.get("geometry_sc") or {}
    LIBRARY["built"][stem] = {
        "grade": report.get("fidelity"),
        "sc": os.path.abspath(sc) if report.get("sc_file") and os.path.exists(sc) else None,
        "geometry_sc": os.path.abspath(geo) if gs.get("file") and gs.get("matches") and os.path.exists(geo) else None}


def _linked_bodies(stem):
    """The solid bodies of a library design at the end of its timeline, as Fusion measured them."""
    if stem not in LIBRARY["docs"]:
        path = os.path.join(LIBRARY["root"], stem + ".timeline.json")
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            expand_linked(doc)
            fb = doc.get("final_bodies")
            LIBRARY["docs"][stem] = ([b for b in fb if isinstance(b, dict) and b.get("solid") is not False]
                                     if isinstance(fb, list) else None)
        except (OSError, ValueError):
            LIBRARY["docs"][stem] = None
    return LIBRARY["docs"][stem]


def _linked_places(step, src, new):
    """Placements (4 x 4, mm) that put the linked design's bodies `src` where Fusion has `new`,
    in the order they are tried. -> (placements, how)"""
    at = (step.get("placement_at_step") or {}).get("transform")
    if isinstance(at, list) and len(at) >= 12 and "+" not in (step.get("full_path") or ""):
        m = _m_cm(at, 10.0)
        if _m_rigid(m):
            return [m], "recorded at the step"
    last = step.get("transform")
    last = _m_cm(last, 10.0) if isinstance(last, list) and len(last) >= 12 else None
    if last is not None and not _m_rigid(last):
        last = None
    # the motion: the first new body on each of its possible sources, turned as Fusion's last
    # placement or along the world axes; then every new body must be carried onto one of its own
    by_vol = collections.defaultdict(list)
    for j, s in enumerate(src):
        if _placed(s) and s.get("volume_mm3") is not None:
            by_vol[round(s["volume_mm3"], 2)].append(j)

    def sources_of(b):
        v = b.get("volume_mm3")
        if v is None:
            return []
        out = []
        for key in (round(v, 2), round(v, 2) - 0.01, round(v, 2) + 0.01):
            out.extend(j for j in by_vol.get(round(key, 2), []) if j not in out and _same_vol(src[j], b)
                       and src[j].get("faces") == b.get("faces"))
        return out

    def carries(m):
        used = set()
        for b in new:
            q = None
            for j in sources_of(b):
                if j in used:
                    continue
                p = _m_pt(m, src[j]["center_of_mass"])
                if max(abs(p[k] - b["center_of_mass"][k]) for k in range(3)) <= 1e-3:
                    q = j
                    break
            if q is None:
                return False
            used.add(q)
        return True

    order = sorted(range(len(new)), key=lambda k: (len(sources_of(new[k])), -(new[k].get("volume_mm3") or 0)))
    first = new[order[0]]
    turns = ([_turn_of(last)] if last is not None else []) + list(AXIS_TURNS)
    fits = []
    for j in sources_of(first)[:20]:
        for f in _rigid_fits([(src[j], first)], turns):
            if not any(_same_place(f, g) for g in fits) and carries(f):
                fits.append(f)
    if not fits and len(new) > 1:
        cands = [sources_of(b) for b in new]
        if all(cands):
            for s0 in cands[order[0]][:20]:
                hit = _copy_by_points(src, new, cands, order, s0)
                if hit and carries(hit[0]):
                    fits.append(hit[0])
                    break
    if len(fits) > 1:
        # a part that looks the same turned: Fusion's last placement decides, if it is one of them
        fits = [f for f in fits if last is not None and _same_place(f, last)]
        if len(fits) != 1:
            raise Skip("several placements carry the linked design's bodies onto Fusion's (a read of "
                       "schema 29 records the one at this step)")
        return fits, "Fusion's last placement"
    if fits:
        return fits, ("Fusion's last placement" if last is not None and _same_place(fits[0], last)
                      else "fitted to the bodies")
    return [], None


def _linked_insert(step, before, after, out, ctx):
    """A linked design's occurrence: its SolidCraft file linked in and placed (see above)."""
    stem = linked_source(step, ctx.get("own_stem"))
    got = LIBRARY["built"].get(stem)
    if got is None:
        raise Skip("the linked design is not migrated in this run")
    path = got["sc"] if got.get("grade") in GOOD_GRADES and got.get("sc") else got.get("geometry_sc")
    if not path or not os.path.exists(path):
        raise Skip("the linked design's own migration does not match Fusion ({})".format(got.get("grade")))
    link = step.get("link") if isinstance(step.get("link"), dict) else {}
    have = library_index()["version"].get(stem)
    if link.get("version") and have and link["version"] != have:
        raise Skip("links version {} of the design; the library holds version {}".format(link["version"], have))
    src = _linked_bodies(stem)
    if not src:
        raise Skip("the linked design's bodies are not recorded")
    new, left = _bodies_kept(before, after)
    if left:
        raise Skip("bodies that stood before changed at the same step")
    if len(new) != len(src) or not all(_placed(b) for b in new):
        raise Skip("the linked design has {} bodies, Fusion placed {}".format(len(src), len(new)))
    places, how = _linked_places(step, src, new)
    if not places:
        raise Skip("no placement carries the linked design's bodies onto Fusion's")
    comp = step.get("component")
    linked = ctx.setdefault("linked_components", {})
    ways = []
    for m in places[:LINK_WAYS]:
        prm = {"path": path, "name": comp, "matrix": [round(v, 12) for v in _m_orthonormal(m)]}
        if linked.get(comp) == path:
            prm["reuse"] = True
        ways.append([{"command": "component.insert_design", "params": prm}])
    out.extend(ways[0])
    linked[comp] = path
    detail = {"linked_design": stem, "linked_grade": got.get("grade"), "linked_placement": how,
              "linked_file": "design" if path == got.get("sc") else "geometry"}
    if len(ways) > 1:
        detail["fallbacks"] = ways[1:]
    return detail


# ---------------------------------------------------------------------------
# Crosslink 2026-12-16: features inside a component whose occurrence is moved
# ---------------------------------------------------------------------------
# Fusion records a feature made in a component in that component's own coordinates (its
# sketches, the faces and bodies it made, a hole's position), while `bodies_after` is where the
# bodies stand in the design. The script builds every feature in the design's own space, so a
# feature of a component placed elsewhere landed where the component's origin is ("no face at",
# "built, but not what Fusion had"). Where the occurrence stood at that step is worked out from
# the data: its recorded transform (the last placement), and for each step that made bodies the
# placement that carries the feature's own bodies onto Fusion's (centre of mass, a point on the
# body, the box). A Snapshot or a joint can move the occurrence between steps, so a placement is
# only carried to the steps between two such moves.

OCC_MOVERS = ("Snapshot", "Joint", "AsBuiltJoint", "RigidGroup")
PLACED_KINDS = ("Sketch", "BoxFeature", "CylinderFeature", "SphereFeature", "HoleFeature",
                "MoveFeature", "RectangularPatternFeature", "ShellFeature",
                # 17 Dec: their edge picks are in the design's coordinates already, the faces
                # they made (read for the picks Fusion did not record well) in the component's
                "FilletFeature", "ChamferFeature")


def _m_mul(a, b):
    return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]


def _m_pt(m, p):
    return [m[i * 4] * p[0] + m[i * 4 + 1] * p[1] + m[i * 4 + 2] * p[2] + m[i * 4 + 3] for i in range(3)]


def _m_dir(m, v):
    return [m[i * 4] * v[0] + m[i * 4 + 1] * v[1] + m[i * 4 + 2] * v[2] for i in range(3)]


def _m_inv(m):
    """Inverse of a rigid placement (rotation and translation)."""
    r = [m[0], m[4], m[8], m[1], m[5], m[9], m[2], m[6], m[10]]
    t = [m[3], m[7], m[11]]
    it = [-(r[i * 3] * t[0] + r[i * 3 + 1] * t[1] + r[i * 3 + 2] * t[2]) for i in range(3)]
    return [r[0], r[1], r[2], it[0], r[3], r[4], r[5], it[1], r[6], r[7], r[8], it[2], 0.0, 0.0, 0.0, 1.0]


def _m_cm(m, scale):
    """A Fusion matrix with its translation scaled (10: centimetres to mm, 0.1 back)."""
    m = [float(v) for v in m[:12]] + [0.0, 0.0, 0.0, 1.0]
    for k in (3, 7, 11):
        m[k] *= scale
    return m


def _m_identity(m, tol=1e-9):
    return all(abs(m[k] - (1.0 if k in (0, 5, 10, 15) else 0.0)) <= tol for k in range(16))


def _m_rigid(m, tol=1e-6):
    """A rotation (no mirror, no scale) and a translation."""
    r = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]]
    for i in range(3):
        for j in range(3):
            d = sum(r[i * 3 + k] * r[j * 3 + k] for k in range(3))
            if abs(d - (1.0 if i == j else 0.0)) > tol:
                return False
    det = (r[0] * (r[4] * r[8] - r[5] * r[7]) - r[1] * (r[3] * r[8] - r[5] * r[6])
           + r[2] * (r[3] * r[7] - r[4] * r[6]))
    return det > 0


def _axis_turns():
    """The 24 turns that take the world axes onto world axes."""
    out = []
    for p in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)):
        for s in ((1, 1, 1), (1, 1, -1), (1, -1, 1), (1, -1, -1),
                  (-1, 1, 1), (-1, 1, -1), (-1, -1, 1), (-1, -1, -1)):
            m = [0.0] * 16
            for i in range(3):
                m[i * 4 + p[i]] = float(s[i])
            m[15] = 1.0
            if _m_rigid(m):
                out.append(m)
    return out


AXIS_TURNS = _axis_turns()


def _box_of(m, bb):
    """The box of a turned box (Fusion's box of a body in a turned component)."""
    lo, hi = bb
    pts = [_m_pt(m, [(lo, hi)[a][0], (lo, hi)[b][1], (lo, hi)[c][2]])
           for a in (0, 1) for b in (0, 1) for c in (0, 1)]
    return [[min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]]


def _same_place(a, b, tol=1e-3):
    return all(abs(a[k] - b[k]) <= (tol if k in (3, 7, 11) else 1e-6) for k in range(16))


def _place_fits(step, comp, turns):
    """The placements (from the turns given) that carry the bodies this step made in `comp` onto
    Fusion's bodies after the step. None when the step has nothing to compare."""
    x = step.get("x") or {}
    after = step.get("bodies_after")
    if x.get("read_in_final_state") or not isinstance(after, list):
        return None
    world = {}
    for b in after:
        if isinstance(b, dict) and b.get("component") == comp and b.get("name"):
            world.setdefault(b["name"], []).append(b)
    pairs = []
    for lb in x.get("bodies") or []:
        if not isinstance(lb, dict) or lb.get("component") not in (None, comp):
            continue
        w = world.get(lb.get("name")) or []
        if len(w) != 1:
            continue
        w = w[0]
        if not all(isinstance(q, list) and len(q) == 3 for q in (lb.get("center_of_mass"), lb.get("pick"),
                                                               w.get("center_of_mass"), w.get("pick"))):
            continue
        lv, wv = lb.get("volume_mm3"), w.get("volume_mm3")
        if lv is None or wv is None or abs(lv - wv) > 1e-6 * max(abs(lv), abs(wv), 1.0):
            continue
        pairs.append((lb, w))
    if not pairs:
        return None
    return _rigid_fits(pairs, turns)


def _rigid_fits(pairs, turns, turned_box=False):
    """The motions (rotation from `turns`, translation from the first centre of mass) that carry
    each first body of the pairs onto the second: centre of mass, pick point and box.

    22 Dec: `turned_box` for a turn Fusion recorded (a copy placed by the matrices at its step).
    A turn that is not one of the world axes' carries a body's box onto a larger box than the
    turned body's own (the box of a turned box): for such a turn the box Fusion measured must lie
    inside the turned one, rather than be it. Centre of mass and pick point are held as before."""
    fits = []
    for r in turns:
        axial = all(min(abs(v), abs(abs(v) - 1.0)) <= 1e-9 for k in (0, 1, 2) for v in r[4 * k:4 * k + 3])
        lc, wc = pairs[0][0]["center_of_mass"], pairs[0][1]["center_of_mass"]
        rc = _m_dir(r, lc)
        m = list(r)
        m[3], m[7], m[11] = wc[0] - rc[0], wc[1] - rc[1], wc[2] - rc[2]
        ok = True
        for lb, w in pairs:
            bb, wbb = lb.get("bbox_mm"), w.get("bbox_mm")
            size = max([bb[1][k] - bb[0][k] for k in range(3)] if bb else [1.0])
            tol = 1e-3 + 1e-6 * size
            for key in ("center_of_mass", "pick"):
                q = _m_pt(m, lb[key])
                if max(abs(q[k] - w[key][k]) for k in range(3)) > tol:
                    ok = False
            if ok and bb and wbb:
                got = _box_of(m, bb)
                btol = 1e-3 * size + 1e-2
                if turned_box and not axial:
                    if any(got[0][k] > wbb[0][k] + btol or got[1][k] < wbb[1][k] - btol for k in range(3)):
                        ok = False
                elif max(abs(got[i][k] - wbb[i][k]) for i in (0, 1) for k in range(3)) > btol:
                    ok = False
            if not ok:
                break
        if ok and not any(_same_place(m, f) for f in fits):
            fits.append(m)
    return fits


def _moved_bodies(before, after, comp):
    """Did a body of `comp` move between two recorded states (same name, same volume)?"""
    def of(lst):
        d = {}
        for b in lst or []:
            if isinstance(b, dict) and b.get("component") == comp and b.get("name"):
                d.setdefault(b["name"], []).append(b)
        return {n: v[0] for n, v in d.items() if len(v) == 1}
    a, b = of(before), of(after)
    for n, x in a.items():
        y = b.get(n)
        if not y or not x.get("center_of_mass") or not y.get("center_of_mass"):
            continue
        va, vb = x.get("volume_mm3") or 0.0, y.get("volume_mm3") or 0.0
        if abs(va - vb) > 1e-6 * max(abs(va), abs(vb), 1.0):
            continue
        if max(abs(x["center_of_mass"][k] - y["center_of_mass"][k]) for k in range(3)) > 1e-4:
            return True
    return False


def _turn_of(m):
    return m[:3] + [0.0] + m[4:7] + [0.0] + m[8:11] + [0.0, 0.0, 0.0, 0.0, 1.0]


def occurrence_places(doc, turns_out=None):
    """-> {timeline position: (placement 4x4 row-major in mm, how it was found)} for the steps
    whose own coordinates are not the design's (see above). `turns_out` gets each component's
    turns that were seen (its last placement's and the fitted ones)."""
    tl = doc.get("timeline") or []
    occ = {}
    for s in tl:
        if s.get("entity") == "Occurrence" and s.get("component"):
            occ.setdefault(s["component"], []).append(s)
    by_path = {}
    for comp, recs in occ.items():
        for r in recs:
            if r.get("full_path"):
                by_path[r["full_path"]] = r
    places = {}
    for comp, recs in occ.items():
        paths = {r.get("full_path") for r in recs if r.get("full_path")}
        if len(paths) > 1:
            continue        # placed more than once: the rebuild makes one copy, which one is unknown
        steps = [i for i, s in enumerate(tl) if s.get("parent_component") == comp]
        if not steps:
            continue
        # the last placement Fusion had, through every occurrence above this one
        static = None
        path = next(iter(paths)) if paths else None
        if path:
            static = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]
            parts = path.split("+")
            for k in range(len(parts)):
                r = by_path.get("+".join(parts[:k + 1])) or (by_path.get(parts[k]) if k else None)
                t = (r or {}).get("transform")
                if not t or len(t) < 12:
                    static = None
                    break
                static = _m_mul(static, _m_cm(t, 10.0))
            if static is not None and not _m_rigid(static):
                static = None
        turns = ([_turn_of(static)] if static else []) + AXIS_TURNS
        # stretches of the timeline in which the occurrence stays where it is
        seg, segs, before = 0, {}, None
        for i, s in enumerate(tl):
            after = s.get("bodies_after") if isinstance(s.get("bodies_after"), list) else None
            if s.get("parent_component") != comp and (
                    s.get("entity") in OCC_MOVERS or
                    (after is not None and before is not None and _moved_bodies(before, after, comp))):
                seg += 1
            segs[i] = seg
            if after is not None:
                before = after
        last = seg
        found = {}
        for i in steps:
            f = _place_fits(tl[i], comp, turns)
            if f:
                found.setdefault(segs[i], []).append(f)
        for i in steps:
            sets = found.get(segs[i])
            m, how = None, None
            if sets:
                agree = [c for c in sets[0] if all(any(_same_place(c, d) for d in o) for o in sets[1:])]
                if len(agree) > 1 and static:
                    agree = [c for c in agree if _same_place(c, static)] or agree
                if len(agree) == 1:
                    m, how = agree[0], "fitted to Fusion's bodies"
            elif static and segs[i] == last:
                m, how = static, "occurrence transform"
            if m is not None and not _m_identity(m):
                places[i] = ([round(v, 12) for v in m], how)
            if m is not None and turns_out is not None:
                turns_out.setdefault(comp, []).append(_turn_of(m))
        if static and turns_out is not None:
            turns_out.setdefault(comp, []).append(_turn_of(static))
    return places


def _fills_its_box(b):
    """Is the body a block along the axes: six faces and the volume of its box?"""
    bb, vol = b.get("bbox_mm"), b.get("volume_mm3")
    if not bb or not vol or b.get("faces") != 6:
        return False
    box = (bb[1][0] - bb[0][0]) * (bb[1][1] - bb[0][1]) * (bb[1][2] - bb[0][2])
    return abs(box - vol) <= 1e-6 * vol


def emit_snapshot(step, out, ctx):
    """A captured position (Snapshot): occurrences moved by hand and kept where they are. Each
    component whose bodies moved is moved by the one rigid motion that carries every body of it
    from where it stood before the step to where it stands after (centre of mass, a point on it,
    its box). The turns tried are those along the world axes and those between the component's
    placements seen elsewhere in the timeline; a motion with another turn is not found.

    2 Jan: a component placed several times has bodies of one name in each copy, and each copy
    is moved by itself. Fusion keeps the order of its bodies through a captured position, so
    the first "Body1" before is the first "Body1" after; a copy is the run of a component's
    bodies up to the next one whose name the run has already. Blocks along the axes may fit
    several turns, all with the same result: one is taken. A component of several bodies turned
    by any other angle is placed by their centres and points."""
    before, after = ctx.get("fusion_bodies"), step.get("bodies_after")
    if not isinstance(after, list) or before is None:
        raise Skip("position capture without the bodies before and after it")

    def by(lst):
        d = {}
        for i, b in enumerate(lst):
            if isinstance(b, dict) and b.get("solid") is not False and b.get("name"):
                d.setdefault((b.get("component"), b["name"]), []).append(i)
        return d
    a, b = by(before), by(after)
    if {k: len(v) for k, v in a.items()} != {k: len(v) for k, v in b.items()}:
        raise Skip("position capture changes which bodies there are")
    partner = {i: j for key in a for i, j in zip(a[key], b[key])}
    copies, current = {}, {}        # (component, number of the copy) -> [(body, where, moved)]
    for i in sorted(partner):
        x, y = before[i], after[partner[i]]
        if not (_placed(x) and _placed(y)):
            raise Skip("position capture of a body without its centre of mass")
        if not _same_vol(x, y):
            raise Skip("position capture changes a body")
        moved = max(abs(x[k][j] - y[k][j]) for k in ("center_of_mass", "pick") for j in range(3)) > 1e-6
        comp = x.get("component")
        n = current.setdefault(comp, 0)
        if any(before[o]["name"] == x["name"] for o, _, _ in copies.get((comp, n)) or []):
            n = current[comp] = n + 1
        copies.setdefault((comp, n), []).append((i, y, moved))
    moves, unsure, turns_of = [], [], {}
    for comp, n in sorted(copies, key=lambda c: (str(c[0]), c[1])):
        lst = sorted(copies[(comp, n)], key=lambda q: before[q[0]]["name"])
        if not any(m for _, _, m in lst):
            continue
        # A body that looks the same turned (a block with its centre and pick point on one
        # axis) fits several turns: then no turn, or the turn between two placements of the
        # component seen elsewhere, is taken, in that order.
        if comp not in turns_of:
            seen = (ctx.get("occ_turns") or {}).get(comp) or []
            likely = [AXIS_TURNS[0]]
            for rb in seen:
                for ra in seen + [AXIS_TURNS[0]]:
                    t = _m_mul(rb, _m_inv(ra))
                    if not any(_same_place(t, u) for u in likely):
                        likely.append(t)
            turns_of[comp] = likely, likely + [
                t for t in AXIS_TURNS if not any(_same_place(t, u) for u in likely)]
        likely, turns = turns_of[comp]
        ends = [(before[i], y) for i, y, _ in lst]
        fits = _rigid_fits(ends, turns)
        if len(fits) > 1 and (any(_same_place(_turn_of(fits[0]), u) for u in likely)
                              or all(_fills_its_box(x) and _fills_its_box(y) for x, y in ends)):
            fits = fits[:1]         # (blocks along the axes: every turn that fits gives the same blocks)
        if not fits and len(ends) > 1:
            # turned by some other angle: with several bodies their centres and points fix it
            hit = _copy_by_points([x for x, _ in ends], [y for _, y in ends],
                                  [[k] for k in range(len(ends))], list(range(len(ends))), 0)
            if hit:
                fits = _rigid_fits(ends, [_turn_of(hit[0])], turned_box=True)
        if not fits:
            raise Skip("the bodies of {} do not move together by one motion that was found".format(comp))
        (moves if len(fits) == 1 else unsure).append((comp, fits, [i for i, _, _ in lst]))
    sure = [f[0] for _, f, _ in moves]
    for comp, fits, idx in unsure:
        # several turns fit and none is likelier: the one motion that other copies make too
        shared = [f for f in fits if any(_same_place(f, m) for m in sure)]
        if len(shared) != 1:
            raise Skip("the bodies of {} do not move together by one motion that was found".format(comp))
        moves.append((comp, shared, idx))
    if not moves:
        return {"carried": True}
    pairs = getattr(ctx.get("names"), "pairs", None)
    if not isinstance(pairs, list) or len(pairs) != len(before):
        pairs = None
    cmds = []                       # [matrix, rebuilt bodies]: copies that move alike in one command
    for comp, fits, idx in moves:
        m, built = [round(v, 12) for v in _m_orthonormal(fits[0])], []
        for i in idx:
            name = before[i]["name"]
            if pairs and pairs[i]:
                built.extend(pairs[i])
            elif len(a[(comp, name)]) == 1:
                built.extend(sc_bodies(name, ctx))
            else:
                raise Skip("a copy of body {} has no counterpart in the rebuild".format(name))
        same = next((c for c in cmds if max(abs(p - q) for p, q in zip(c[0], m)) <= 1e-6), None)
        if same:
            same[1].extend(built)
        else:
            cmds.append([m, built])
    for m, built in cmds:
        out.append({"command": "solid.move", "params": {"bodies": built, "matrix": m}})
    return {"moved_components": [c for c, _, _ in moves]}


def _placed_emit(handler, wstep, out, ctx):
    """Run a handler on a placed step. A box turned off the world axes is built where Fusion
    recorded it and then moved into place (SolidCraft's box stands along the axes)."""
    mark = len(out)
    detail = handler(wstep, out, ctx) or {}
    m = wstep.get("_place_after")
    if m is not None:
        made = [c for c in out[mark:] if c.get("command") in ("solid.box", "solid.cylinder", "solid.sphere")]
        names = [b.get("name") for b in (wstep.get("x") or {}).get("bodies") or []]
        if len(made) != 1 or made[0]["params"].get("operation") != "new" or len(names) != 1 \
                or not names[0] or names[0] in {b.get("name") for b in ctx.get("built") or []}:
            raise Skip("turned primitive that is not a new body of its own")
        made[0]["params"]["body_name"] = names[0]
        out.append({"command": "solid.move", "params": {"bodies": [names[0]], "matrix": m}})
        detail = dict(detail, moved_into_place=True)
    return detail


def placed_step(step, m):
    """The step with what Fusion recorded in its component's coordinates carried into the
    design's (m: the occurrence's placement, 4x4 row-major, mm). None when nothing changes."""
    import copy
    s = copy.deepcopy(step)
    kind = s.get("entity")
    changed = False

    def pt(q):
        return [round(v, 9) for v in _m_pt(m, q)] if isinstance(q, list) and len(q) == 3 else q

    def dv(q):
        return [round(v, 12) for v in _m_dir(m, q)] if isinstance(q, list) and len(q) == 3 else q

    if kind == "Sketch":
        sk = s.get("sketch") or {}
        t = sk.get("transform")
        if not t or len(t) < 12:
            return None
        sk["transform_local"] = t
        sk["transform"] = [round(v, 12) for v in _m_cm(_m_mul(m, _m_cm(t, 10.0)), 0.1)]
        if (sk.get("plane") or {}).get("name") in ORIGIN_PLANES:
            sk["plane"] = dict(sk["plane"], name=None, component_plane=sk["plane"]["name"])
        return s

    x = s.get("x") or {}
    if kind == "BoxFeature" and not any(
            all(abs(m[k] - r[k]) <= 1e-9 for k in (0, 1, 2, 4, 5, 6, 8, 9, 10)) for r in AXIS_TURNS):
        # turned off the world axes: built where Fusion recorded it, then moved into place
        s["_place_after"] = m
        return s
    for f in x.get("faces") or []:
        sf = f.get("surface") or {}
        for k in ("origin",):
            if sf.get(k):
                sf[k] = pt(sf[k])
        for k in ("normal", "axis"):
            if sf.get(k):
                sf[k] = dv(sf[k])
        if f.get("point"):
            f["point"] = pt(f["point"])
        if f.get("bbox_mm"):
            f["bbox_mm"] = _box_of(m, f["bbox_mm"])
        changed = True
    for b in x.get("bodies") or []:
        for k in ("center_of_mass", "pick"):
            if b.get(k):
                b[k] = pt(b[k])
        if b.get("bbox_mm"):
            b["bbox_mm"] = _box_of(m, b["bbox_mm"])
        changed = True
    if s.get("face_points") and s.get("face_pick_source") == "faces":
        s["face_points"] = [pt(q) for q in s["face_points"]]
        changed = True
    p = x.get("props") or {}
    if kind == "HoleFeature":
        for k, f in (("position", pt), ("direction", dv)):
            v = p.get(k)
            if isinstance(v, dict) and v.get("_") == "point" and v.get("mm"):
                p[k] = dict(v, mm=f(v["mm"]))
            elif isinstance(v, dict) and v.get("_") == "vector" and v.get("v"):
                p[k] = dict(v, v=f(v["v"]))
        changed = True
    if kind == "RectangularPatternFeature":
        for k in ("directionOne", "directionTwo"):
            v = p.get(k)
            if isinstance(v, dict) and v.get("_") == "vector" and v.get("v"):
                p[k] = dict(v, v=dv(v["v"]))
                changed = True
    if kind == "MoveFeature":
        inv = _m_inv(m)
        tr = p.get("transform") or {}
        if tr.get("row_major_cm"):
            p["transform"] = dict(tr, row_major_cm=_m_cm(_m_mul(_m_mul(m, _m_cm(tr["row_major_cm"], 10.0)), inv), 0.1))
            changed = True
        if s.get("transform"):
            s["transform"] = _m_cm(_m_mul(_m_mul(m, _m_cm(s["transform"], 10.0)), inv), 0.1)
            changed = True
    return s if changed else None


def emit_move(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    if not names:
        raise Skip("move has no recorded bodies")
    m = ((x.get("props") or {}).get("transform") or {}).get("row_major_cm") or step.get("transform")
    if not m or len(m) < 12:
        raise Skip("move has no transform")
    m = [round(v, 12) for v in m[:12]]
    for k in (3, 7, 11):
        m[k] = round(m[k] * 10.0, 9)   # centimetres to millimetres
    out.append({"command": "solid.move", "params": {
        "bodies": [b for n in names for b in sc_bodies(n, ctx)], "matrix": m + [0.0, 0.0, 0.0, 1.0]}})
    return {"bodies": names}


def _body_records(v):
    """The recorded body dicts of a described body or list of bodies (name, bbox_mm, volume_mm3)."""
    if isinstance(v, dict) and v.get("_") == "body":
        return [v.get("body") or {}]
    if isinstance(v, dict) and v.get("_") == "list":
        return [(it or {}).get("body") or {} for it in v.get("items") or []]
    return []


def _sc_bodies_by_shape(recs, ctx):
    """The rebuilt bodies of recorded Fusion bodies, found by shape where names are not unique
    (a split leaves "Body1" and "Body1"; a name then stands for one of them only). Each record is
    the body among Fusion's bodies before the step with its name, extent and volume; its partner
    in the rebuild is the one match_bodies pairs with it. -> [[names] per record] or None"""
    before, built = ctx.get("fusion_bodies") or [], ctx.get("built")
    if not before or built is None or not recs:
        return None
    pairs = match_bodies(before, built)[0].pairs or []
    got, used = [], set()
    for r in recs:
        bb, vol = r.get("bbox_mm"), r.get("volume_mm3")
        if not bb or vol is None:
            return None
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        hits = []
        for i, b in enumerate(before):
            fbb, fv = b.get("bbox_mm"), b.get("volume_mm3")
            if i in used or b.get("name") != r.get("name") or not fbb or fv is None:
                continue
            d = max(abs(fbb[j][k] - bb[j][k]) for j in range(2) for k in range(3))
            if d <= 1e-4 * size + 1e-5 and abs(fv - vol) <= 1e-5 * max(abs(vol), 1.0):
                hits.append(i)
        if len(hits) != 1 or not (pairs[hits[0]] if hits[0] < len(pairs) else None):
            return None
        used.add(hits[0])
        got.append(list(pairs[hits[0]]))
    return got


def emit_combine(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    target = _body_names(ins.get("targetBody"))
    tools = _body_names(ins.get("toolBodies"))
    # Two bodies of one name (the target and a tool both "Body1" after a split): the name stands
    # for one of them only, and the combine was written against itself. Such bodies are found by
    # their shape; the combine by names stays as the fallback.
    by_shape = None
    seen = [b.get("name") for b in ctx.get("fusion_bodies") or []]
    if len(target) == 1 and tools and any(seen.count(n) > 1 for n in target + tools):
        by_shape = _sc_bodies_by_shape(_body_records(ins.get("targetBody"))
                                       + _body_records(ins.get("toolBodies")), ctx)
        if by_shape and (len(by_shape[0]) != 1 or
                         set(by_shape[0]) & {b for g in by_shape[1:] for b in g}):
            by_shape = None
    if len(target) != 1 or not tools:
        raise Skip("combine has no recorded target and tools")
    op = {"0": "join", "1": "cut", "2": "intersect"}.get(str(step.get("operation")))
    if not op:
        raise Skip("combine operation {} unknown".format(step.get("operation")))
    kept = _tools_kept_apart(step, ctx) if op == "join" and not (
        x.get("props") or {}).get("isNewComponent") else []
    apart = [t for t, _ in kept]
    if apart:
        by_shape = None     # the tools by shape would hold the ones kept apart
        # Crosslink 16 Dec (c-diff): a tool that does not touch the target stays a body of its
        # own in Fusion (under a new name); SolidCraft's join keeps it in the target as a
        # separate lump, so the target came out with the tool's volume in it (+42 %). The tool
        # takes Fusion's new name, where no other body has it (and the step is checked).
        tools = [n for n in tools if n not in apart]
        taken = {b.get("name") for b in ctx.get("built") or []}
        for t, new in kept:
            sc = sc_bodies(t, ctx)
            if len(sc) == 1 and new not in taken:
                out.append({"command": "body.rename", "params": {"body": sc[0], "name": new}})
                taken.add(new)
        if not tools:
            return {"target": target[0], "tools": [], "operation": op, "tools_kept_apart": apart}
    if (x.get("props") or {}).get("isNewComponent"):
        raise Skip("combine into a new component")
    detail = {"target": target[0], "tools": tools, "operation": op}
    shaped = None
    if by_shape:
        shaped = {"target": by_shape[0][0], "tools": [b for g in by_shape[1:] for b in g],
                  "operation": op}
        if step.get("keep_tools"):
            shaped["keep_tools"] = True
    try:
        if len(sc_bodies(target[0], ctx)) > 1:
            raise Skip("combine target {} is several separate lumps in the rebuild".format(target[0]))
        params = {"target": sc_body(target[0], ctx),
                  "tools": [b for n in tools for b in sc_bodies(n, ctx)], "operation": op}
    except Skip:
        if not shaped:
            raise
        params = None
    if params and step.get("keep_tools"):
        params["keep_tools"] = True
    if shaped and shaped != params:
        out.append({"command": "solid.combine", "params": shaped})
        detail["found_by"] = "shape"
        if params:
            detail["fallback"] = [{"command": "solid.combine", "params": params}]
        return detail
    out.append({"command": "solid.combine", "params": params})
    if apart:
        detail["tools_kept_apart"] = apart
    return detail


def _tools_kept_apart(step, ctx):
    """The tools of a join that Fusion left a body of their own: after the step there is a body
    of a name that was not there before, with the tool's volume and box.
    -> [(tool name, its name after the step)]"""
    after = step.get("bodies_after")
    if not isinstance(after, list):
        return []
    before = {b.get("name") for b in ctx.get("fusion_bodies") or []}
    new = [b for b in after if b.get("name") not in before and b.get("volume_mm3")
           and b.get("bbox_mm")]
    items = (((_x(step).get("inputs") or {}).get("toolBodies") or {}).get("items")) or []
    out = []
    for it in items:
        tb = (it or {}).get("body") or {}
        v, bb = tb.get("volume_mm3"), tb.get("bbox_mm")
        if not v or not bb or not tb.get("name"):
            continue
        for b in new:
            if abs(b["volume_mm3"] - v) <= 1e-6 * abs(v) + 1e-6 and all(
                    abs(b["bbox_mm"][i][k] - bb[i][k]) <= 1e-4 for i in range(2) for k in range(3)):
                out.append((tb["name"], b["name"]))
                new.remove(b)
                break
    return out


def emit_hole(step, out, ctx):
    x = _x(step)
    p = x.get("props") or {}
    pos, d = _unwrap(p.get("position")), _unwrap(p.get("holeDiameter"))
    if not pos or not d:
        raise Skip("hole has no recorded position or diameter")
    params = {"position": pos, "diameter": d, "type": "simple"}
    # Fusion's hole types: 0 simple, 1 counterbore, 2 countersink.
    kind = p.get("holeType") or 0
    if kind == 1:
        cd, ch = _unwrap(p.get("counterboreDiameter")), _unwrap(p.get("counterboreDepth"))
        if not cd or not ch:
            raise Skip("counterbore has no recorded diameter or depth")
        params.update(type="counterbore", cb_diameter=cd, cb_depth=ch)
    elif kind == 2:
        cd, ca = _unwrap(p.get("countersinkDiameter")), _unwrap(p.get("countersinkAngle"))
        if not cd or not ca:
            raise Skip("countersink has no recorded diameter or angle")
        params.update(type="countersink", cs_diameter=cd, cs_angle=ca)
    elif kind != 0:
        raise Skip("hole type {} unknown".format(kind))
    # Tap types: 0 none, 1 clearance (a plain hole of that diameter), 2 tapped, 3 taper tapped.
    tap = p.get("holeTapType") or 0
    tapped = None     # the tapped hole as Fusion has it: its class, and modelled or cosmetic
    if tap == 2:
        ti = p.get("tappedHoleInfo") or {}
        des = (ti.get("threadDesignation") or "").strip()
        if des:
            params["thread"] = des
            # Crosslink 16 Dec (c-diff): Fusion drills a tapped hole at the middle of the class's
            # minor diameter (M12 6H: 10.274 mm), which SolidCraft refuses for a bare thread (its
            # drills run from the basic minor diameter to the standard drill, 10.106 to 10.2 mm);
            # with the class it takes the class's limits. An H or B class only, whose limits
            # hold every drill the bare thread takes; the hole without it stays the fallback.
            cls = str((p.get("tappedHoleInfo") or {}).get("threadClass") or "").strip()
            if cls[-1:] in ("H", "B"):
                params["thread_class"] = cls
    elif tap not in (0, 1):
        raise Skip("taper tapped holes are not translated yet")
    direction = _unwrap(p.get("direction"))
    if direction:
        params["direction"] = direction
    ext = p.get("extentDefinition") or {}
    depth = _unwrap(ext.get("distance")) if isinstance(ext, dict) else None
    etype = ext.get("type") if isinstance(ext, dict) else None
    if depth:
        params["depth"] = depth
    elif etype not in ("ThroughAllExtentDefinition", "AllExtentDefinition"):
        raise Skip("hole extent {} is not translated yet".format(etype))
    tip = _unwrap(p.get("tipAngle"))
    if depth and tip and not str(tip).startswith("180"):
        if params["type"] == "simple":
            params["type"] = "drilled"
        params["tip_angle"] = tip
    detail = {"diameter": d, "type": params["type"], "thread": params.get("thread")}
    modeled = _modeled_tap_way(step, params, ctx, out)
    # Fusion keeps a hole on its face when a parameter moves the face (a plate made thicker).
    # SolidCraft drills from a fixed point, which is then inside the part or above it, and a point
    # on no face is refused. Started above the part instead, the hole runs along its direction to
    # the first face it meets, which is the hole's face as long as nothing stands above it. Where
    # something does, the step no longer matches Fusion, and the plain hole is used (fallback).
    # Only where the step can be checked against Fusion's bodies.
    # Crosslink 16 Dec (c-diff): a hole on several sketch points is one hole per point; only the
    # first (`position`) was made, and the others were missing (3 of 4 screw holes).
    hp = p.get("holePositionDefinition") or {}
    sp = hp.get("sketchPoints") or {} if isinstance(hp, dict) else {}
    more = [it.get("world") for it in sp.get("items") or []] \
        if hp.get("type") == "SketchPointsHolePositionDefinition" else []
    if len(more) > 1 and sp.get("count") == len(more) and all(
            isinstance(w, list) and len(w) == 3 for w in more):
        # The sketch points are in their component's frame where `position` (the first point)
        # is in the assembly's: the others are moved as the first one is.
        try:
            at0 = [float(v) for v in pos]
            off = [at0[i] - float(more[0][i]) for i in range(3)]
            ats = [at0] + [[round(float(w[i]) + off[i], 9) for i in range(3)] for w in more[1:]]
        except (TypeError, ValueError, IndexError):
            ats = []
        if ats:
            lift = _hole_lift(step, pos, direction, ctx)
            lifts = [_hole_lift(step, a, direction, ctx) for a in ats]
            starts = [lifts, ats] if depth and all(lifts) else [ats]
            ways = [[{"command": "solid.hole", "params": dict(pr, position=a)} for a in at]
                    for pr in _hole_class_ways(params) for at in starts]
            # the one hole at `position`, as before, last
            ways += [[{"command": "solid.hole", "params": dict(pr, position=a)}]
                     for pr in _hole_class_ways(params)
                     for a in ([lift, pos] if lift and depth else [pos])]
            out.extend(ways[0])
            detail["fallbacks"] = ways[1:]
            detail["holes"] = len(ats)
            return detail
    lift = _hole_lift(step, pos, direction, ctx)
    if params.get("thread_class") or modeled:
        starts = [lift, pos] if lift and depth else [pos]
        ways = [[{"command": "solid.hole", "params": dict(pr, position=a)}]
                for pr in _hole_class_ways(params) for a in starts]
        if modeled:
            ways.insert(0, modeled)
            detail["modeled_thread"] = "Fusion's groove"
            detail["strict_ways"] = [0]      # the groove must take what Fusion's took
        out.extend(ways[0])
        detail["fallbacks"] = ways[1:]
        return detail
    ways = [dict(params)]
    if lift and depth:
        ways.insert(0, dict(params, position=lift))
    if tapped:
        # The tapped hole with Fusion's class (and modelled where Fusion models the thread) is
        # tried first; the hole as written before stays as the fallback. A modelled thread's
        # groove is cut with SolidCraft's profile, not Fusion's rounded root, so that way must
        # also change the body's volume as Fusion's did (strict_ways, as for emit_thread).
        ways = [dict(w, **tapped) for w in ways] + ways
        detail["thread_class"] = tapped["thread_class"]
        if tapped.get("modeled"):
            detail["modeled"] = True
            detail["strict_ways"] = list(range(len(ways) // 2))
    out.append({"command": "solid.hole", "params": ways[0]})
    if tapped:
        detail["fallbacks"] = [[{"command": "solid.hole", "params": w}] for w in ways[1:]]
        detail["fallback"] = detail["fallbacks"][0]
    elif len(ways) > 1:
        detail["fallback"] = [{"command": "solid.hole", "params": ways[1]}]
    tip_first = _drilled_tip_first(step, params, ctx)
    if tip_first:
        detail["kernel_ways"] = [tip_first]
    return detail


# A step SolidCraft's kernel refused (as opposed to one it built differently from Fusion).
KERNEL_REFUSAL = re.compile(r"SMLib|SmApi")
# ... and one it refused because the body already failed its check before the step: another way
# to write the step meets the same body and is refused the same way.
INPUT_FAILS_CHECK = re.compile(r"as it was before this feature|already fails it")


def _drilled_tip_first(step, params, ctx):
    """A drilled hole (a depth and a drill point) as its two parts: the point's cone cut first,
    then the hole flat-bottomed to the same depth -> [commands] or None.

    Crosslink 19 Dec: SolidCraft's kernel refused a drilled hole whose point only just breaks
    through the far side of a wall of an imported body (Fusion kept 0.1 mm2 of the point's cone)
    in its boolean ("no radial sector lies between the faces"); cut as the cone first and the
    flat-bottomed hole after it, the same hole built, with Fusion's volume and faces (the other
    order, and a cylinder for the hole, were refused). The cone stands where the hole's floor
    is, along its direction, with the hole's diameter and point angle; it cuts the bodies
    Fusion's hole changed. Tried only after the kernel refused the hole (`kernel_ways`)."""
    if params.get("type") != "drilled" or params.get("thread") or not params.get("depth") \
            or not params.get("direction") or not ctx.get("cli"):
        return None
    p = _x(step).get("props") or {}
    try:
        depth = float(p["extentDefinition"]["distance"]["value"]) * 10.0
        dia = float(p["holeDiameter"]["value"]) * 10.0
        tip = float(p["tipAngle"]["value"])                # radians
        pos = [float(c) for c in params["position"]]
        dv = [float(c) for c in params["direction"]]
    except (KeyError, TypeError, ValueError):
        return None
    n = math.sqrt(sum(c * c for c in dv))
    if len(pos) != 3 or len(dv) != 3 or n < 1e-9 or depth <= 0 or dia <= 0 \
            or not (1e-3 < tip < math.pi - 1e-3):
        return None
    dv = [c / n for c in dv]
    r = dia / 2.0
    cone = {"command": "solid.cone", "params": {
        "base": [round(pos[k] + dv[k] * depth, 9) for k in range(3)], "radius": round(r, 9),
        "height": round(r / math.tan(tip / 2.0), 9), "axis": [round(c, 12) for c in dv],
        "operation": "cut"}}
    flat = {k: v for k, v in params.items() if k != "tip_angle"}
    flat["type"] = "simple"
    made = _with_targets(step, [cone, {"command": "solid.hole", "params": flat}], ctx)
    return made


def _modeled_tap_way(step, params, ctx, out):
    """A tapped hole whose thread Fusion modelled, as Fusion made it: the hole drilled plain at
    its diameter into the body Fusion drilled, then Fusion's groove (_thread_exact_way) over the
    stretch its flanks cover. -> [commands] or None.

    Crosslink 16 Dec (c-diff). The hole was made with a cosmetic thread (no groove), and the
    body standing in the hole (a bolt modelled in place) was drilled as well."""
    x = _x(step)
    p = x.get("props") or {}
    th = p.get("thread") or {}
    ti = p.get("tappedHoleInfo") or {}
    if p.get("holeTapType") != 2 or not th.get("isModeled") or not ti.get("isInternal") \
            or ti.get("isTapered") or not params.get("depth"):
        return None
    body = _only_body(step, ctx)
    faces = x.get("faces") or []
    flanks = [f for f in faces if (f.get("surface") or {}).get("type") == "NurbsSurface"
              and f.get("bbox_mm")]
    try:
        rmaj = float(ti["majorDiameter"]) * 5.0
        rhole = float(str(_unwrap(p.get("holeDiameter"))).split()[0]) / 2.0
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    roots = [f for f in faces if (f.get("surface") or {}).get("type") == "Cylinder"
             and f.get("bbox_mm") and abs((f["surface"].get("radius_mm") or 0) - rmaj) < 1e-6]
    if not body or not flanks or len(roots) != 1:
        return None
    ax = _unit(roots[0]["surface"]["axis"])
    k = max(range(3), key=lambda i: abs(ax[i]))
    if abs(abs(ax[k]) - 1.0) > 1e-9:
        return None
    lo = min(f["bbox_mm"][0][k] for f in flanks)
    hi = max(f["bbox_mm"][1][k] for f in flanks)
    o = roots[0]["surface"]["origin"]
    pt = list(o)
    pt[(k + 1) % 3] += rhole
    pt[k] = 0.5 * (lo + hi)
    groove = _thread_exact_way(step, ctx, roots[0], ti, {"isRightHanded": ti.get("isRightHanded")},
                               ([round(v, 9) for v in pt], (lo, hi)), k, lo, hi, body,
                               sum(1 for c in out if c.get("command") == "sketch.create"))
    if not groove:
        return None
    hole = {k2: v for k2, v in params.items() if k2 not in ("thread", "thread_class")}
    hole["targets"] = [body]
    return [{"command": "solid.hole", "params": hole}] + groove


def _hole_class_ways(params):
    """A tapped hole's params with its thread class, then without it (as before 16 Dec)."""
    if not params.get("thread_class"):
        return [params]
    return [params, {k: v for k, v in params.items() if k != "thread_class"}]


def _hole_lift(step, pos, direction, ctx):
    """A start point for a hole outside every body, back along its direction. -> [x,y,z] or None"""
    if not isinstance(step.get("bodies_after"), list) or not ctx.get("cli"):
        return None
    try:
        pos = [float(c) for c in pos]
        dv = [float(c) for c in direction]
    except (TypeError, ValueError):
        return None
    n = math.sqrt(sum(c * c for c in dv))
    if len(pos) != 3 or len(dv) != 3 or n < 1e-9:
        return None
    boxes = [b.get("bbox_mm") for b in (ctx.get("fusion_bodies") or []) + step["bodies_after"]
             if b.get("bbox_mm")]
    if not boxes:
        return None
    lo = [min(b[0][k] for b in boxes) for k in range(3)]
    hi = [max(b[1][k] for b in boxes) for k in range(3)]
    reach = math.sqrt(sum((hi[k] - lo[k]) ** 2 for k in range(3))) + 1.0
    return [round(pos[k] - dv[k] / n * reach, 9) for k in range(3)]


def emit_delete_face(step, out, ctx):
    """Crosslink 16 Dec: Fusion's Delete Face (it heals the body, so a solid stays solid) as
    `face.delete` with heal, the faces given by a point on each, per body. The faces are read
    before the step (`deletedFaces`, schema 28); an older read has none and the step stays
    frozen."""
    x = _x(step)
    ins = x.get("inputs") or {}
    v = ins.get("deletedFaces")
    if not isinstance(v, dict):
        why = (ins.get("input_errors") or {}).get("deletedFaces")
        raise Skip("Delete Face has no recorded faces ({})".format(
            why or "extracted before schema 28"))
    items = [v] if v.get("_") == "face" else (v.get("items") or [])
    if v.get("_") == "list" and v.get("count", 0) > len(items):
        raise Skip("Delete Face of {} faces is larger than what was recorded".format(v["count"]))
    per = collections.OrderedDict()
    for it in items:
        f = (it or {}).get("face") if isinstance(it, dict) and it.get("_") == "face" else None
        if not f or not f.get("point"):
            raise Skip("a deleted face has no recorded point")
        per.setdefault(f.get("body"), []).append(f["point"])
    if not per:
        raise Skip("Delete Face has no recorded faces")
    for body, pts in per.items():
        params = {"faces": pts, "heal": True}
        if body:
            params["body"] = sc_body(body, ctx)
        out.append({"command": "face.delete", "params": params})
    return {"faces": sum(len(p) for p in per.values())}


def emit_remove(step, out, ctx):
    x = _x(step)
    names = []
    try:
        names = _body_names((x.get("inputs") or {}).get("body"))
    except Skip:
        names = []
    if not names:
        # The removed body is the one that was there before the step and is not after it.
        after = step.get("bodies_after")
        before = ctx.get("fusion_bodies")
        if isinstance(after, list) and before:
            left = {b.get("name") for b in after}
            names = [b.get("name") for b in before if b.get("name") not in left]
            if not names and ctx.get("built") is not None:
                # Two bodies of one name (the halves of a split): tell them apart by shape.
                still = [_sig(b) for b in after]
                paired = match_bodies(before, ctx["built"])[0]
                sc = [n for i, b in enumerate(before) if _sig(b) not in still
                      for n in (paired.pairs[i] or [])]
                if sc:
                    out.append({"command": "solid.remove", "params": {"bodies": sc}})
                    return {"bodies": sc, "found_by": "shape"}
    if not names:
        raise Skip("remove has no recorded body")
    out.append({"command": "solid.remove", "params": {"bodies": [b for n in names for b in sc_bodies(n, ctx)]}})
    return {"bodies": names}


def emit_scale(step, out, ctx):
    x = _x(step)
    p, ins = x.get("props") or {}, x.get("inputs") or {}
    names = _body_names(ins.get("inputEntities"))
    if not names:
        raise Skip("scale has no recorded bodies")
    pt = ins.get("point")
    # a sketch point is recorded in its sketch and in the world: the scale takes the world one
    origin = pt.get("world") if isinstance(pt, dict) and pt.get("_") == "sketch_point" \
        else _unwrap(pt)
    if not (isinstance(origin, list) and len(origin) == 3):
        raise Skip("scale has no recorded base point")
    params = {"bodies": [b for n in names for b in sc_bodies(n, ctx)], "origin": origin}
    if p.get("scaleFactor"):
        params["factor"] = _unwrap(p["scaleFactor"])
    elif p.get("xScale"):
        params["factors"] = [_unwrap(p.get(k)) for k in ("xScale", "yScale", "zScale")]
    else:
        raise Skip("scale has no recorded factor")
    out.append({"command": "solid.scale", "params": params})
    return {"bodies": names}


def expand_linked(doc):
    """Schema 25 writes the bodies of a linked design once (`linked_sets`) and a marker
    {"linked_set": n} where they stand in a body list; put the records back."""
    sets = doc.get("linked_sets")
    if not isinstance(sets, dict):
        return doc

    def unpack(lst):
        out = []
        for b in lst:
            if isinstance(b, dict) and "linked_set" in b and "name" not in b:
                out.extend(sets.get(str(b["linked_set"])) or [])
            else:
                out.append(b)
        return out

    for rec in doc.get("timeline") or []:
        if isinstance(rec.get("bodies_after"), list):
            rec["bodies_after"] = unpack(rec["bodies_after"])
    if isinstance(doc.get("final_bodies"), list):
        doc["final_bodies"] = unpack(doc["final_bodies"])
    return doc


class Names(dict):
    """Fusion body name -> rebuilt body name. `matched` counts paired Fusion bodies, which is
    more than the entries when Fusion has two bodies of one name in one component (a split
    leaves "Body1" and "Body1"); the name then stands for the one paired last."""
    matched = 0
    pairs = None    # per Fusion body, in list order: the rebuilt bodies paired with it, or None


# 20 Nov: bodies that came in from one of Fusion's state files are Fusion's geometry, but the two
# kernels measure them apart (an IO shield in an assembly: same extent, 1510.3 against 1506.2 mm3,
# 0.27 %). When such a body is first paired, the difference is written down per rebuilt body name;
# later checks subtract it, so a step that really changes the body is still held to the strict
# limit. Thread id -> {rebuilt body name: (SolidCraft volume minus Fusion volume) / SolidCraft volume}.
# 16 Dec: as a share of the body, not in mm3. A lofted body came in 0.21 % (4,400 mm3) apart; a
# shell then cut it to a twelfth of that volume, and the same 4,400 mm3 were 2.4 % of the shelled
# body: enough to hide a later cut that removed nothing at all. A body that shrinks now carries
# a correspondingly smaller correction.
vol_offset = {}
IMPORT_VOLUME_TOL = 5e-3     # pairing a body straight out of Fusion's state file


def _sv(sb):
    """A rebuilt body's volume, less the measuring difference noted when it came from Fusion."""
    v = sb.get("volume_mm3")
    if v is None:
        return None
    return v * (1.0 - (vol_offset.get(threading.get_ident()) or {}).get(sb.get("name"), 0.0))


def match_bodies(fusion, built, fresh=(), closed=False):
    """Pair Fusion's bodies with the rebuild's by extent and volume. -> ({fusion: built}, ok)

    fresh: names of rebuilt bodies that just came in from Fusion's state file (looser volume).
    closed: an open rebuilt body (no volume) never stands for a Fusion solid; for the judgement
    of a design's end result (see the note at the test below)."""
    names, used = Names(), set()
    names.pairs = [None] * len(fusion)
    for fi, fb in enumerate(fusion):
        bb, vol = fb.get("bbox_mm"), fb.get("volume_mm3")
        if not bb:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        best, best_d = None, None
        for sb in built:
            if sb.get("name") in used:
                continue
            sbb = sb.get("bbox") or {}
            if not sbb.get("min"):
                continue
            d = max(max(abs(sbb["min"][k] - bb[0][k]), abs(sbb["max"][k] - bb[1][k]))
                    for k in range(3))
            sv = _sv(sb)
            if d > 1e-3 * size + 1e-3:
                continue
            # 19 Nov: the two kernels do not measure every body alike (an imported
            # extruder part: 0.37 % apart; a turntable and an extrusion mount: 0.21 %). With the
            # same extent and the same number of faces half a percent is allowed; a missing
            # hole or fillet changes the face count and keeps the strict limit.
            vtol = 5e-3 if fb.get("faces") and fb.get("faces") == sb.get("faces") else 2e-3
            if sb.get("name") in fresh:
                vtol = max(vtol, IMPORT_VOLUME_TOL)
            if vol and sv is not None and abs(sv - vol) > max(vtol * abs(vol), BODY_VOLUME_FLOOR_MM3):
                continue
            # 19 Dec: SolidCraft measures every closed body it builds; a rebuilt body with no
            # volume is open (a state file read as a shell of 94 of its 96 faces). It is not
            # Fusion's solid body, however well its extent fits.
            # 20 Dec: only where the end result is judged. In the step check such a body is
            # nearly always Fusion's own state read as a shell (bought parts of a linked design,
            # a derived board: both STEP readers leave them open), and refusing it there refused
            # the frozen step and every step after it (three night designs lost their grade,
            # one 39 of 66 step checks).
            if closed and vol and sv is None:
                continue
            if best_d is None or d < best_d:
                best, best_d = sb.get("name"), d
        if best:
            names[fb.get("name")] = best
            names.matched += 1
            names.pairs[fi] = [best]
            used.add(best)
    # Crosslink 2026-11-16: Fusion's box of a body inside a rotated component is the box of the
    # turned local box, so it is too large (a fan turned 45 degrees reads 162 mm wide instead
    # of 115). Such a body is paired by volume and centre of mass, with the rebuilt body's
    # extent lying inside Fusion's.
    for fi, fb in enumerate(fusion):
        if names.pairs[fi] is not None:
            continue
        bb, vol, com = fb.get("bbox_mm"), fb.get("volume_mm3"), fb.get("center_of_mass")
        if not bb or not vol or not com:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        tol = 1e-3 * size + 1e-2
        best, best_d = None, None
        for sb in built:
            sbb, sc, sv = sb.get("bbox") or {}, sb.get("center_of_mass"), _sv(sb)
            if sb.get("name") in used or not sbb.get("min") or not sc or sv is None:
                continue
            vt = IMPORT_VOLUME_TOL if sb.get("name") in fresh else 2e-3
            if abs(sv - vol) > max(vt * abs(vol), BODY_VOLUME_FLOOR_MM3):
                continue
            if not all(sbb["min"][k] >= bb[0][k] - tol and sbb["max"][k] <= bb[1][k] + tol
                       for k in range(3)):
                continue
            d = max(abs(sc[k] - com[k]) for k in range(3))
            # 19 Nov: Fusion's centre of mass is not exact (a lead screw nut turned 45
            # degrees: 0.21 mm off on a 31 mm box, volume equal to 0.004 %). Volume and extent
            # are already checked above, so one percent of the size is allowed here.
            if d <= max(tol, 1e-2 * size) and (best_d is None or d < best_d):
                best, best_d = sb.get("name"), d
        if best:
            names[fb.get("name")] = best
            names.matched += 1
            names.pairs[fi] = [best]
            used.add(best)
    # Crosslink 2026-11-15: one Fusion body can be several separate lumps (an imported QR code
    # is 68 modules in one body). A STEP import brings each lump in as a body of its own, so a
    # Fusion body left without a partner may be a group of rebuilt bodies: those inside its
    # extent whose volumes add up to its volume.
    groups = {}
    if names.matched < len(names):
        names.matched = len(names)
    for fi, fb in enumerate(fusion):
        if names.pairs[fi] is not None:
            continue
        bb, vol = fb.get("bbox_mm"), fb.get("volume_mm3")
        if not bb or not vol:
            continue
        size = max(max(bb[1][k] - bb[0][k] for k in range(3)), 1e-6)
        tol = 1e-3 * size + 1e-3
        inside = []
        for sb in built:
            sbb = sb.get("bbox") or {}
            if sb.get("name") in used or not sbb.get("min"):
                continue
            if all(sbb["min"][k] >= bb[0][k] - tol and sbb["max"][k] <= bb[1][k] + tol
                   for k in range(3)):
                inside.append(sb)
        if len(inside) < 2:
            continue

        def whole(group):
            # 17 Dec: lumps of one body have the faces of the body between them. Rebuilt bodies
            # that touch have more: the faces where they meet, and faces Fusion's join merged
            # across them (an extrude left a body of its own beside the one Fusion joined it
            # to). Such a group is not Fusion's body, even with its volume and extent.
            ff, bf = fb.get("faces"), [sb.get("faces") for sb in group]
            if ff and all(bf) and sum(bf) > ff:
                return False
            total = sum(sb.get("volume_mm3") or 0 for sb in group)
            lo = [min(sb["bbox"]["min"][k] for sb in group) for k in range(3)]
            hi = [max(sb["bbox"]["max"][k] for sb in group) for k in range(3)]
            return (all(abs(lo[k] - bb[0][k]) <= tol and abs(hi[k] - bb[1][k]) <= tol
                        for k in range(3))
                    and abs(total - vol) <= max(2e-3 * abs(vol), BODY_VOLUME_FLOOR_MM3))

        fits = whole(inside)
        if not fits and len(inside) <= 12:
            # Crosslink 2026-11-16: lumps of a neighbouring body can lie inside this body's
            # extent as well (two mirrored halves overlap); look for the lumps that make it up.
            import itertools
            for n in range(len(inside) - 1, 1, -1):
                hit = next((g for g in itertools.combinations(inside, n) if whole(g)), None)
                if hit:
                    inside, fits = list(hit), True
                    break
        if fits:
            members = [sb.get("name") for sb in inside]
            names[fb.get("name")] = members[0]
            names.matched += 1
            names.pairs[fi] = members
            groups[fb.get("name")] = members
            used.update(members)
    ok = names.matched == len(fusion) and len(used) == len(built)
    return names, ok, groups


def change_differs(fusion_before, fusion_after, built_before, names_before, groups_before,
                   built, names, groups):
    """-> why the volume this step added or took away differs from Fusion's, or None.

    For a step written with another command than Fusion's: the bodies may pass the check
    against Fusion's (a few per mille of volume) and still not be what Fusion made, when the
    other command extends the faces around differently (a face moved next to a curved one).
    What the step changed is compared instead, which a small change does not hide in."""
    vol_b = {b.get("name"): b.get("volume_mm3") for b in built_before or []}
    vol_a = {b.get("name"): b.get("volume_mm3") for b in built or []}
    before = {b.get("name"): b.get("volume_mm3") for b in fusion_before or []}
    for fb in fusion_after:
        n, va = fb.get("name"), fb.get("volume_mm3")
        if va is None:
            continue
        vb = before.get(n)
        if vb is None:
            return "{}: no body of that name before the step".format(n)
        try:
            ra = sum(vol_a[x] for x in (groups or {}).get(n) or [names[n]])
            rb = sum(vol_b[x] for x in (groups_before or {}).get(n) or [names_before[n]])
        except (KeyError, TypeError):
            if va == vb:
                continue      # a body the step left alone (the check against Fusion's saw it)
            return "{}: no counterpart before and after the step".format(n)
        want, got = va - vb, ra - rb
        if abs(want) > BODY_VOLUME_FLOOR_MM3 and abs(got + want) < 0.1 * abs(want):
            # 30 Dec: a small change on a big body is less than the measuring noise allowed
            # below: a face moved 2 mm the wrong way (+25 mm3, not -25, on about 1,000,000) passed
            return "{}: the step changed its volume by {:.3f} mm3, the opposite of Fusion's {:.3f} mm3".format(
                n, got, want)
        if abs(got - want) > 1e-2 * abs(want) + 2e-4 * abs(va) + BODY_VOLUME_FLOOR_MM3:
            return "{}: the step changed its volume by {:.3f} mm3, Fusion by {:.3f} mm3".format(
                n, got, want)
    return None


def faces_change_differs(fusion_before, fusion_after, built_before, names_before, groups_before,
                         built, names, groups):
    """-> why the number of faces this step added or took away differs from Fusion's, or None.

    For a step written another way than Fusion's (`kernel_ways`): the same volume can come with
    other faces, and a later step that picks a face by a point then finds another one. Measured
    19 Dec: an extrude of a face written as an Offset Face of it matched its step's bodies, but
    Fusion's extrude had made one face more, and a later extrude of a face nearby took the
    larger face the offset had left and cut 0.5 % too much."""
    fb_b = {b.get("name"): b.get("faces") for b in fusion_before or []}
    fc_b = {b.get("name"): b.get("faces") for b in built_before or []}
    fc_a = {b.get("name"): b.get("faces") for b in built or []}
    for fb in fusion_after:
        n, fa = fb.get("name"), fb.get("faces")
        fbb = fb_b.get(n)
        if not isinstance(fa, int) or not isinstance(fbb, int):
            return "{}: Fusion's face count was not recorded".format(n)
        try:
            ra = sum(fc_a[x] for x in (groups or {}).get(n) or [names[n]])
            rb = sum(fc_b[x] for x in (groups_before or {}).get(n) or [names_before[n]])
        except (KeyError, TypeError):
            if fa == fbb:
                continue
            return "{}: no counterpart before and after the step".format(n)
        if ra - rb != fa - fbb:
            return "{}: the step changed its faces by {:+d}, Fusion by {:+d}".format(
                n, ra - rb, fa - fbb)
    return None


def explain_mismatch(fusion, built, names, groups):
    """Why the bodies do not pair up, in a few words per body (for the coverage report)."""
    # Crosslink 2026-11-16: by `pairs`, not by name: an imported assembly has "Body1" in every
    # component, and counting names made 130 paired bodies of a board look unpaired.
    pairs = getattr(names, "pairs", None) or [None] * len(fusion)
    used = {b for pr in pairs if pr for b in pr}
    left = [b for b in built if b.get("name") not in used and (b.get("bbox") or {}).get("min")]
    out = []
    for fi, fb in enumerate(fusion):
        if pairs[fi] or not fb.get("bbox_mm"):
            continue
        if fb.get("solid") is False and not left:
            out.append("{} ({}): surface body, not in what the STEP import brought in".format(
                fb.get("name"), fb.get("component")))
            if len(out) >= 3:
                break
            continue
        bb, vol = fb["bbox_mm"], fb.get("volume_mm3") or 0.0
        best = None
        for sb in left:
            d = max(max(abs(sb["bbox"]["min"][k] - bb[0][k]), abs(sb["bbox"]["max"][k] - bb[1][k]))
                    for k in range(3))
            if best is None or d < best[0]:
                best = (d, sb)
        if best is None:
            out.append("{}: no rebuilt body left for it".format(fb.get("name")))
        else:
            sv = best[1].get("volume_mm3") or 0.0
            out.append("{}: nearest is {}, extent off by {:.3f} mm, volume {:.3f} vs {:.3f} mm3 ({:+.2f} %)".format(
                fb.get("name"), best[1].get("name"), best[0], sv, vol,
                (sv - vol) / vol * 100.0 if vol else 0.0))
        if len(out) >= 3:
            break
    extra = len(built) - len(used)
    if extra > 0 and len(out) < 3:
        out.append("{} rebuilt bodies have no Fusion partner".format(extra))
    return out


def _plane_of(v):
    """{origin, normal} out of a described construction plane or planar face."""
    if isinstance(v, dict) and v.get("_") == "construction_plane" and v.get("origin") and v.get("normal"):
        return {"origin": v["origin"], "normal": v["normal"]}
    if isinstance(v, dict) and v.get("_") == "face":
        sf = v["face"].get("surface") or {}
        if sf.get("type") == "Plane" and sf.get("origin") and sf.get("normal"):
            return {"origin": sf["origin"], "normal": sf["normal"]}
    return None


def _mirror_plane_of_elements(x):
    """The plane of a mirror from the copy it made (schema 28 `elements`): the copy's transform
    is the reflection x -> R x + t with R = I - 2 n n^T and t = 2 d n for the plane n.x = d.
    -> {origin, normal} in mm, or None where no element is such a reflection."""
    for el in ((x.get("elements") or {}).get("items") or []):
        m = ((el or {}).get("transform") or {}).get("row_major_cm")
        if not isinstance(m, list) or len(m) != 16:
            continue
        r = [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]]
        t = [m[3] * 10.0, m[7] * 10.0, m[11] * 10.0]
        a = [[(1.0 if i == j else 0.0) - r[i][j] for j in range(3)] for i in range(3)]  # 2 n n^T
        k = max(range(3), key=lambda i: a[i][i])
        if a[k][k] < 1.0:
            continue                        # the identity (the original) or not a reflection
        n = _unit(a[k])
        if not n or any(abs(a[i][j] - 2.0 * n[i] * n[j]) > 1e-6 for i in range(3) for j in range(3)):
            continue
        d = _dot(t, n) / 2.0
        if any(abs(t[i] - 2.0 * d * n[i]) > 1e-6 * max(1.0, abs(d)) for i in range(3)):
            continue
        return {"origin": [round(d * c, 9) for c in n], "normal": [round(c, 12) for c in n]}
    return None


def _features_of_input(it, ctx):
    """The rebuild's features of the step a pattern or mirror repeats, or None. By the step's place
    in the timeline where it was recorded: names repeat (every component has its Extrude1)."""
    feats = ctx.get("sc_features") or {}
    i = it.get("timeline_index")
    return feats.get(i) if isinstance(i, int) else feats.get(it.get("name"))


def _note_features(step, made, ctx):
    """Which of the rebuild's features a step became, under its name and its place in the timeline.
    `made` None: none, its result was taken from Fusion. 1 Jan: a hole that was built, did not
    match and was frozen kept the name its try had; a later hole got that name, and a pattern of
    the frozen hole repeated the later one."""
    feats = ctx.setdefault("sc_features", {})
    for k in (step.get("name"), step.get("index")):
        if made:
            feats[k] = made
        else:
            feats.pop(k, None)


def _mirror_features(ie, ctx):
    """The rebuild's features a mirror of features repeats, or None if it mirrors no features."""
    items = (ie or {}).get("items") if isinstance(ie, dict) and ie.get("_") == "list" else None
    if not items or any(not isinstance(it, dict) or it.get("_") != "object" or
                        not str(it.get("type") or "").endswith("Feature") for it in items):
        return None
    if ie.get("count", 0) > len(items):
        raise Skip("mirror of {} features is larger than what was recorded".format(ie["count"]))
    feats = []
    for it in items:
        got = _features_of_input(it, ctx)
        if not it.get("name") or not got:
            raise Skip("mirror repeats {}, which is not in the rebuild".format(it.get("name") or "a feature"))
        feats.extend(got)
    return feats


def emit_mirror(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    pr = x.get("props") or {}
    ie = ins.get("inputEntities") or pr.get("inputEntities")
    # Crosslink 16 Dec: the plane from the copy's transform where the plane would not read (schema 28)
    plane = _plane_of(ins.get("mirrorPlane")) or _plane_of(pr.get("mirrorPlane")) \
        or _mirror_plane_of_elements(x)
    feats = _mirror_features(ie, ctx)
    if feats is not None:
        # Crosslink 16 Dec: a mirror of features (an extrude, a hole) repeats them on the other
        # side, joined or cut as they were. SolidCraft mirrors features into a new body unless
        # told to combine; which of the two is Fusion's result is checked against its bodies.
        if not plane:
            raise Skip("mirror has no recorded plane")
        base = {"features": feats, "plane": plane}
        out.append({"command": "solid.mirror", "params": dict(base, combine=True)})
        return {"features": feats,
                "fallback": [{"command": "solid.mirror", "params": base}]}
    names = _body_names(ins.get("inputEntities"))
    if not names or not plane:
        raise Skip("mirror has no recorded bodies or plane")
    params = {"bodies": [b for n in names for b in sc_bodies(n, ctx)], "plane": plane}
    if pr.get("isCombine"):
        params["combine"] = True
    out.append({"command": "solid.mirror", "params": params})
    return {"bodies": names}


def _split_plane_from_faces(x):
    """The plane a split cut along, from the faces it made, where its tool was not recorded.

    Crosslink 16 Dec: Fusion would not give the splitting tool of two splits (the property
    raises; schema 28 records why), while the faces the split made were recorded. Where every
    one of them is planar and they all lie in one plane, the body was cut along that plane (an
    extended tool cuts through, and so does a plane). -> {origin, normal} or None. The step is
    checked against Fusion's bodies like any other, so a split that only cut part way does not
    match and stays frozen."""
    faces = x.get("faces") or []
    if not faces or len(faces) != x.get("face_count"):
        return None
    if (x.get("props") or {}).get("isSplittingToolExtended") is False:
        return None       # a tool that was not extended may end inside the body
    o = n = None
    for f in faces:
        sf = f.get("surface") or {}
        if sf.get("type") != "Plane" or not sf.get("normal") or not (sf.get("origin") or f.get("point")):
            return None
        q = f.get("point") or sf["origin"]
        if o is None:
            o, n = q, _unit(sf["normal"])
            if not n:
                return None
            continue
        m = _unit(sf["normal"])
        if not m or abs(abs(_dot(m, n)) - 1.0) > 1e-9:
            return None
        if abs(_dot([q[i] - o[i] for i in range(3)], n)) > 1e-6:
            return None
    return {"origin": [round(v, 9) for v in o], "normal": [round(v, 12) for v in n]}


def _on_face(p, f, tol=1e-4):
    """Could point p lie on face f (a face record)? Within its extent, and on its surface where
    that is a plane or a cylinder; of other surfaces only the extent is known."""
    bb = f.get("bbox_mm")
    if not p or not bb or any(p[k] < bb[0][k] - tol or p[k] > bb[1][k] + tol for k in range(3)):
        return False
    sf = f.get("surface") or {}
    o = sf.get("origin")
    if sf.get("type") == "Plane" and o and sf.get("normal"):
        n = _unit(sf["normal"])
        return bool(n) and abs(_dot([p[i] - o[i] for i in range(3)], n)) <= tol
    if sf.get("type") == "Cylinder" and o and sf.get("axis") and sf.get("radius_mm"):
        a = _unit(sf["axis"])
        d = [p[i] - o[i] for i in range(3)]
        along = _dot(d, a)
        return bool(a) and abs(math.sqrt(max(0.0, _dot(d, d) - along * along)) - sf["radius_mm"]) <= tol
    return True


def _boxes_meet(a, b, tol=1e-6):
    return bool(a and b) and all(a[0][k] <= b[1][k] + tol and b[0][k] <= a[1][k] + tol
                                 for k in range(3))


def _split_by_body_faces(x, ins, names, ctx):
    """A split whose tool is a solid body (schema 28 `splitting_tool_faces`): SolidCraft cuts
    with a body's faces (`tool_sheet` "faces"), each picked by a point, and refuses a face that
    does not cut the body. -> [command lists], one per choice of faces, the likeliest first:
    the faces a face the split made lies on, those whose extent meets the split bodies', all
    of them; for one cutting face also that face extended. [] where this does not apply."""
    t = ins.get("splittingTool")
    faces = [f for f in ins.get("splitting_tool_faces") or [] if f.get("point")]
    if not (isinstance(t, dict) and t.get("_") == "body") or not faces \
            or len(faces) != len(ins.get("splitting_tool_faces") or []) \
            or ins.get("splitting_tool_face_count"):
        return []
    tb = sc_body(t["body"].get("name"), ctx)
    boxes = {}
    for it in (ins.get("splitBodies") or {}).get("items") or []:
        b = (it or {}).get("body") or {}
        boxes[b.get("name")] = b.get("bbox_mm")
    made = [f.get("point") for f in x.get("faces") or [] if f.get("point")]
    cut = [f for f in faces if any(_on_face(p, f) for p in made)]
    near = [f for f in faces if any(_boxes_meet(f.get("bbox_mm"), bb) for bb in boxes.values())]
    ways, seen = [], []
    for sel, sheet in ((cut, "faces"), (near, "faces"), (faces, "faces"),
                       (cut if len(cut) == 1 else [], "extended")):
        key = (sheet, [f["point"] for f in sel])
        if not sel or key in seen:
            continue
        seen.append(key)
        way = []
        for n in names:
            mine = [f for f in sel if _boxes_meet(f.get("bbox_mm"), boxes.get(n))] \
                if boxes.get(n) else sel
            if not mine:
                continue
            params = {"body": sc_body(n, ctx), "tool": {"body": tb, "point": mine[0]["point"]}}
            if sheet == "faces":
                params["tool_sheet"] = "faces"
                if len(mine) > 1:
                    params["tool_faces"] = [f["point"] for f in mine[1:]]
            way.append({"command": "solid.split_body", "params": params})
        if way:
            ways.append(way)
    return ways


def _split_plane_from_curve(step, t, ctx):
    """The plane a sketch line splits along: through the line and its sketch's normal (Fusion
    sweeps a sketch curve along the normal into the sheet it splits with). The line in the
    model is the schema 28 `world` of the tool, else the sketch's own line of the same token
    carried into the model by the sketch's frame. -> {origin, normal} or None."""
    if not (isinstance(t, dict) and t.get("_") == "sketch_entity" and t.get("type") == "SketchLine"):
        return None
    sk = None
    for st in ctx.get("timeline") or []:
        if (st.get("index") or 0) >= (step.get("index") or 0):
            break
        if st.get("entity") == "Sketch" and (st.get("sketch") or {}).get("name") == t.get("sketch"):
            sk = st["sketch"]
    frame = plane_frame(sk) if sk else None
    if not frame:
        return None
    o, xd, yd = frame["origin"], frame["x_dir"], frame["y_dir"]
    n = _unit([xd[1] * yd[2] - xd[2] * yd[1], xd[2] * yd[0] - xd[0] * yd[2],
               xd[0] * yd[1] - xd[1] * yd[0]])
    w = t.get("world") or {}
    a, b = w.get("start"), w.get("end")
    if w.get("type") != "Line3D" or not a or not b:
        c = next((c for c in sk.get("curves") or [] if t.get("token") and c.get("token") == t["token"]
                  and c.get("type") == "line" and c.get("start") and c.get("end")), None)
        if c is None:
            return None
        za, zb = ((c.get("z_mm") or {}).get(k, 0.0) for k in ("start", "end"))
        a, b = ([o[i] + q[0] * xd[i] + q[1] * yd[i] + z * n[i] for i in range(3)]
                for q, z in ((c["start"], za), (c["end"], zb)))
    m = _unit([b[i] - a[i] for i in range(3)])
    if not n or not m:
        return None
    nn = _unit([m[1] * n[2] - m[2] * n[1], m[2] * n[0] - m[0] * n[2], m[0] * n[1] - m[1] * n[0]])
    if not nn:
        return None
    return {"origin": [round(v, 9) for v in a], "normal": [round(v, 12) for v in nn]}


def emit_split(step, out, ctx):
    x = _x(step)
    ins = x.get("inputs") or {}
    names = _body_names(ins.get("splitBodies"))
    plane = _plane_of(ins.get("splittingTool"))
    if not names:
        raise Skip("split has no recorded body")
    tool = None
    t = ins.get("splittingTool")
    if not plane and isinstance(t, dict) and t.get("_") == "face" and (t["face"].get("point")
                                                                      and t["face"].get("body")):
        # a curved face: SolidCraft splits along that face's surface, extended
        tool = {"body": sc_body(t["face"]["body"], ctx), "point": t["face"]["point"]}
    if not plane and not tool and not t:
        plane = _split_plane_from_faces(x)
    if not plane and not tool:
        # Crosslink 17 Dec: a solid body as the tool (its faces, schema 28), a sketch line
        ways = _split_by_body_faces(x, ins, names, ctx)
        kind = "body faces" if ways else "sketch line"
        line = _split_plane_from_curve(step, t, ctx)
        # the plane of the faces the split made, where they all lie in one (a guess the step's
        # check decides on, after the line)
        flat = _split_plane_from_faces(x) if line else None
        for pl in (line, flat):
            if pl and (pl is line or pl != line):
                ways.append([{"command": "solid.split_body", "params": {"body": sc_body(n, ctx),
                                                                         "plane": pl}}
                             for n in names])
        if ways:
            out.extend(ways[0])
            detail = {"bodies": names, "tool": kind}
            if len(ways) > 1:
                detail["fallbacks"] = ways[1:]
            return detail
    if not plane and not tool:
        raise Skip("split tool is not a plane or a face of a body")
    for n in names:
        params = {"body": sc_body(n, ctx)}
        if plane:
            params["plane"] = plane
        else:
            params["tool"] = tool
        out.append({"command": "solid.split_body", "params": params})
    return {"bodies": names, "tool": "plane" if plane else "face"}


def emit_copy_body(step, out, ctx):
    x = _x(step)
    names = _body_names((x.get("inputs") or {}).get("sourceBody") or (x.get("props") or {}).get("sourceBody"))
    if not names:
        raise Skip("copy has no recorded source body")
    out.append({"command": "solid.move", "params": {
        "bodies": [b for n in names for b in sc_bodies(n, ctx)], "copy": True,
        "matrix": [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]}})
    return {"bodies": names}


def _pattern_subject(x, ctx):
    """What a pattern repeats -> {"features": [...]} or {"bodies": [...]} in the rebuild."""
    ie = (x.get("inputs") or {}).get("inputEntities") or (x.get("props") or {}).get("inputEntities")
    if not isinstance(ie, dict) or not ie.get("items"):
        raise Skip("pattern has no recorded inputs")
    if ie.get("count", 0) > len(ie["items"]):
        raise Skip("pattern of {} entities is larger than what was recorded".format(ie["count"]))
    kinds = {it.get("_") if isinstance(it, dict) else None for it in ie["items"]}
    if kinds == {"body"}:
        return {"bodies": [b for it in ie["items"] for b in sc_bodies(it["body"].get("name"), ctx)]}
    if kinds == {"object"}:
        feats = []
        for it in ie["items"]:
            nm = it.get("name")
            if not nm:
                raise Skip("pattern repeats a feature whose name was not recorded (before schema 21)")
            got = _features_of_input(it, ctx)
            if not got:
                raise Skip("pattern repeats {}, which is not in the rebuild".format(nm))
            feats.extend(got)
        return {"features": feats}
    if kinds == {"face"}:
        # SolidCraft patterns features, bodies or components, not faces. Faces that are all the
        # faces one earlier feature made, and only those, are that feature's: it is patterned.
        got = _faces_feature(ie["items"], x, ctx)
        if got:
            return {"features": got}
    raise Skip("pattern of {} is not translated yet".format(
        "/".join(sorted(str(k) for k in kinds))))


def _faces_feature(items, x, ctx):
    """The rebuild's features of the one earlier step whose recorded faces are exactly these
    (by point), or None. -> [feature names]"""
    pts = [((it.get("face") or {}).get("point")) for it in items]
    if not pts or any(not p or len(p) != 3 for p in pts):
        return None

    def near(p, q):
        return q and len(q) == 3 and max(abs(a - b) for a, b in zip(p, q)) < 1e-6
    hits = []
    for st in ctx.get("timeline") or []:
        if st.get("x") is x:
            break               # the pattern itself: only steps before it
        made = [f.get("point") for f in ((st.get("x") or {}).get("faces") or [])]
        if made and len(made) == len(pts) and all(any(near(p, q) for q in made) for p in pts) \
                and all(any(near(q, p) for p in pts) for q in made):
            hits.append(st)
    if len(hits) != 1:
        return None
    return (ctx.get("sc_features") or {}).get(hits[0].get("index")) or None


def _count_of(v):
    e = _unwrap(v)
    if e is None:
        raise Skip("pattern has no recorded quantity")
    return e


def emit_rect_pattern(step, out, ctx):
    x = _x(step)
    pr = x.get("props") or {}
    params = _pattern_subject(x, ctx)
    extent = pr.get("patternDistanceType") == 0      # 0: distance is first to last, 1: spacing
    orig = {}
    for n, (dk, qk, sk, sym) in enumerate((
            ("directionOne", "quantityOne", "distanceOne", "isSymmetricInDirectionOne"),
            ("directionTwo", "quantityTwo", "distanceTwo", "isSymmetricInDirectionTwo")), 1):
        q = pr.get(qk) or {}
        if n == 2 and (q.get("value") or 1) <= 1:
            continue
        d = _unwrap(pr.get(dk))
        dist = _unwrap(pr.get(sk))
        if not d or dist is None:
            raise Skip("pattern direction {} was not recorded".format(n))
        count = _count_of(q)
        tag = "" if n == 1 else "2"
        params["dir{}".format(n)] = [round(c, 9) for c in d]
        params["count{}".format(n)] = count
        params["spacing{}".format(n)] = "({}) / (({}) - 1)".format(dist, count) if extent else dist
        if pr.get(sym):
            params["alignment" + tag] = "center"
            if extent and (q.get("value") or 0) % 2 == 1:
                # Symmetric, the distance runs from the original to the last copy on each
                # side (a die's pips: 3 over 40 mm stand at -40, 0 and 40).
                orig["spacing{}".format(n)] = params["spacing{}".format(n)]
                params["spacing{}".format(n)] = "({}) / ((({}) - 1) / 2)".format(dist, count)
    plain = dict(params, **orig) if orig else None     # as written before (16 Dec)
    ways = [params]
    # Crosslink 17 Dec: Fusion's own list of the copies (schema 28) where it was read, the guess
    # from the faces the pattern made where it was not
    skip, known = _pattern_skip_from_elements(step, pr, params, extent)
    if not known:
        skip = _pattern_left_out(step, pr, params, extent, ctx) if "features" in params else None
    if skip:
        ways.insert(0, dict(params, skip=skip))
    if plain is not None and plain != params:
        ways.append(plain)
    detail = {"pattern": sorted(k for k in params if k in ("features", "bodies"))[0]}
    if skip:
        detail["instances_left_out"] = len(skip)
        if known:
            detail["instances_left_out_from"] = "elements"
    out.append({"command": "solid.pattern.rectangular", "params": ways[0]})
    if len(ways) > 1:
        detail["fallbacks"] = [[{"command": "solid.pattern.rectangular", "params": w}]
                               for w in ways[1:]]
    return detail


def _pattern_left_out(step, pr, params, extent, ctx):
    """The copies of a feature pattern that Fusion did not make, as SolidCraft numbers them.

    Fusion lets single instances be switched off, and the timeline does not say which (its
    list of them is not read). The faces the pattern made say where copies are: a copy of the
    patterned features stands where their faces, moved by its offset, are among them. -> the
    copy numbers to leave out (`skip`), or None when every copy is there or it cannot be told."""
    made = [f.get("point") for f in (step.get("x") or {}).get("faces") or [] if f.get("point")]
    if not made or len(made) != (step.get("x") or {}).get("face_count"):
        return None
    names = [it.get("name") for it in (((step.get("x") or {}).get("inputs") or {}).get(
        "inputEntities") or {}).get("items") or []]
    seeds = [s for s in ctx.get("timeline") or [] if s.get("name") in names
             and (s.get("index") or 0) < (step.get("index") or 0)]
    if len(seeds) != len(names):
        return None
    pts = [f.get("point") for s in seeds for f in (s.get("x") or {}).get("faces") or []
           if f.get("point")]
    if not pts:
        return None
    axes = _pattern_axes(pr, params, extent)
    if axes is None:
        return None
    skip, total = [], 0
    for i, (_, o1) in enumerate(axes[0]):
        for j, (_, o2) in enumerate(axes[1]):
            num = i * len(axes[1]) + j + 1
            if num == 1:
                continue
            total += 1
            off = [o1[k] + o2[k] for k in range(3)]
            here = any(max(abs(p[k] + off[k] - q[k]) for k in range(3)) < 1e-3
                       for p in pts for q in made)
            if not here:
                skip.append(num)
    return skip if skip and len(skip) < total else None


def _pattern_axes(pr, params, extent):
    """Per direction of a rectangular pattern, its copies as SolidCraft orders them:
    [(k, offset in mm)], or None where that cannot be told (see _pattern_left_out)."""
    axes = []
    for n, (qk, sk) in enumerate((("quantityOne", "distanceOne"), ("quantityTwo", "distanceTwo")), 1):
        if "dir{}".format(n) not in params:
            axes.append([(0, [0.0, 0.0, 0.0])])
            continue
        count = int(round(float(((pr.get(qk) or {}).get("value")) or 0)))
        dist = ((pr.get(sk) or {}).get("value"))
        if count < 2 or dist is None:
            return None
        step_mm = dist * 10.0 / (count - 1) if extent else dist * 10.0
        if params.get("alignment" + ("" if n == 1 else "2")) == "center":
            if count % 2 == 0:
                return None
            if extent:
                step_mm *= 2.0     # see emit_rect_pattern: the distance is per side
            order = [0] + [k * sgn for k in range(1, count // 2 + 1) for sgn in (1, -1)]
        else:
            order = list(range(count))
        d = _unit(params["dir{}".format(n)])
        axes.append([(k, [k * step_mm * c for c in d]) for k in order])
    return axes


def _pattern_skip_from_elements(step, pr, params, extent):
    """The copies of a rectangular pattern that Fusion did not make, from its own list of them.

    Crosslink 17 Dec (schema 28 `elements`): each copy with whether it is switched off
    (`suppressed`) and its transform from the original (row-major, centimetres). A copy of the
    rebuild is the element whose transform moves by the copy's offset, turning nothing. ->
    (skip, True) with the copy numbers to leave out (an empty list when every copy is there),
    or (None, False) where the elements were not read or do not answer for every copy; the
    guess from the faces the pattern made (_pattern_left_out) is used then."""
    els = (((step.get("x") or {}).get("elements") or {}).get("items")) or []
    if not els or (((step.get("x") or {}).get("elements") or {}).get("count") or 0) > len(els):
        return None, False
    moves = []
    for el in els:
        m = ((el or {}).get("transform") or {}).get("row_major_cm")
        if not isinstance(m, list) or len(m) != 16 or not isinstance(el.get("suppressed"), bool):
            return None, False
        if any(abs(m[4 * i + j] - (1.0 if i == j else 0.0)) > 1e-9 for i in range(3) for j in range(3)):
            return None, False             # a pattern of rectangular copies only moves them
        moves.append(([m[3] * 10.0, m[7] * 10.0, m[11] * 10.0], el["suppressed"]))
    axes = _pattern_axes(pr, params, extent)
    if axes is None:
        return None, False
    skip, total = [], 0
    for i, (_, o1) in enumerate(axes[0]):
        for j, (_, o2) in enumerate(axes[1]):
            num = i * len(axes[1]) + j + 1
            off = [o1[k] + o2[k] for k in range(3)]
            hits = [s for t, s in moves if max(abs(t[k] - off[k]) for k in range(3)) < 1e-3]
            if len(hits) != 1:
                return None, False
            if num == 1:
                if hits[0]:
                    return None, False     # the original itself is never left out
                continue
            total += 1
            if hits[0]:
                skip.append(num)
    if total + 1 != len(moves) or len(skip) >= total:
        return None, False
    return skip, True


def emit_circ_pattern(step, out, ctx):
    x = _x(step)
    pr = x.get("props") or {}
    params = _pattern_subject(x, ctx)
    ax = pr.get("axis") or (x.get("inputs") or {}).get("axis")
    if not isinstance(ax, dict):
        raise Skip("pattern axis was not recorded")
    kind = ax.get("_")
    if kind == "construction_axis" and ax.get("origin") and ax.get("direction"):
        params["axis"] = {"origin": ax["origin"], "dir": ax["direction"]}
    elif kind == "face" and (ax.get("face") or {}).get("point"):
        params["axis"] = {"face": ax["face"]["point"]}
    elif kind == "edge" and (ax.get("edge") or {}).get("point"):
        params["axis"] = {"edge": ax["edge"]["point"]}
    else:
        raise Skip("pattern axis {} is not translated yet".format(kind))
    params["count"] = _count_of(pr.get("quantity"))
    ang = _unwrap(pr.get("totalAngle"))
    if ang:
        params["angle"] = ang
    if pr.get("isSymmetric"):
        params["alignment"] = "center"
    out.append({"command": "solid.pattern.circular", "params": params})
    return {"pattern": sorted(k for k in params if k in ("features", "bodies"))[0]}


def _in_sketch_plane(c, name, ctx):
    """Does a profile centroid as Fusion gives it lie in its sketch's plane, read either as
    sketch or as model coordinates (see profile_point)? A sketch can hold curves off its plane
    (projected from elsewhere), which the rebuild draws flat in the plane."""
    if not c or len(c) < 3:
        return False
    if abs(c[2]) < 1e-6:
        return True
    frame = (ctx.get("fusion_frames") or {}).get(name)
    if not frame:
        return False
    o, x, y = frame["origin"], frame["x_dir"], frame["y_dir"]
    n = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    return abs(sum((c[i] - o[i]) * n[i] for i in range(3))) < 1e-4


def _loft_section(sec, ctx, tag="Loft"):
    """One Fusion loft section -> a section of solid.loft: regions of one sketch, found by area
    and centroid among the regions the engine finds there, or a planar face of a body."""
    e = sec.get("entity") or {}
    kind = e.get("_")
    if kind == "face":
        f = e.get("face") or {}
        if (f.get("surface") or {}).get("type") != "Plane" or not f.get("point"):
            raise Skip("loft section is a face that is not planar")
        out = {"face": f["point"]}
        got = (ctx.get("names") or {}).get(f.get("body"))
        if got:
            out["body"] = got
        return out
    if kind == "profile":
        profs = [e]
    elif kind == "list":
        profs = e.get("items") or []
        if e.get("count", 0) > len(profs):
            raise Skip("loft section of {} entities is larger than what was recorded".format(e["count"]))
        if not profs or any((p or {}).get("_") != "profile" for p in profs):
            raise Skip("loft section holds something other than sketch profiles")
    else:
        raise Skip("loft section of {} is not translated yet".format(kind or e.get("type")))
    names = {p.get("sketch") for p in profs}
    if len(names) != 1 or None in names:
        raise Skip("loft section takes profiles of several sketches")
    name = names.pop()
    if name not in ctx["sketches"]:
        raise Skip("needs sketch {}, which was not translated".format(name))
    if not all(_in_sketch_plane(p.get("centroid_raw"), name, ctx) for p in profs):
        # Crosslink 17 Dec: drawn at its height above the plane (schema 28 `z_mm`)
        got = _section_at_height(profs, name, ctx, tag)
        if got:
            return got
        raise Skip("loft section lies off its sketch's plane")
    idx = match_profiles([{"sketch": name, "area_mm2": p.get("area_mm2"),
                           "centroid_model": p.get("centroid_raw")} for p in profs], ctx)
    if not idx:
        # the sketch's curves off its plane, drawn flat in it, can split the section's region
        got = _section_at_height(profs, name, ctx, tag)
        if got:
            return got
        raise Skip("a loft section is not one of the regions of sketch {}".format(name))
    return {"sketch": (ctx.get("sc_sketch") or {}).get(name), "profiles": idx}


def _curve_heights(c):
    """The heights above its sketch's plane of a sketch curve's defining points (schema 28
    `z_mm`; a point without one lies in the plane), or None for a circle or arc that is not
    parallel to the plane (schema 28 `normal`)."""
    if c.get("normal"):
        return None
    zs = [(c.get("z_mm") or {}).get(k, 0.0) for k in ("start", "end", "center") if c.get(k)]
    zs += [q[2] if len(q) > 2 else 0.0 for q in c.get("samples") or [] if q]
    return zs


def _flat_curve_cmd(c, curves):
    """One sketch curve drawn by its x and y, or None for a kind not drawn here."""
    kind, cons = c.get("type"), bool(c.get("construction"))
    if kind == "line" and c.get("start") and c.get("end"):
        if math.hypot(c["end"][0] - c["start"][0], c["end"][1] - c["start"][1]) < ZERO_LINE_MM:
            return []
        return [{"command": "sketch.line", "params": {"points": [c["start"][:2], c["end"][:2]],
                                                      "construction": cons}}]
    if kind == "circle" and c.get("center") and c.get("radius_mm") is not None:
        return [{"command": "sketch.circle.center", "params": {
            "center": c["center"][:2], "radius": c["radius_mm"], "construction": cons}}]
    if kind == "arc" and c.get("center") and c.get("start") and c.get("end"):
        return [{"command": "sketch.arc.center_point", "params": {
            "center": c["center"][:2], "start": c["start"][:2], "end": c["end"][:2],
            "construction": cons}}]
    if kind in ("fitted_spline", "fixed_spline", "control_spline", "conic") and c.get("samples"):
        pts = [[q[0], q[1]] for q in c["samples"] if q]
        if len(pts) > SPLINE_POINTS:
            k = (len(pts) - 1) / float(SPLINE_POINTS - 1)
            pts = [pts[int(round(i * k))] for i in range(SPLINE_POINTS)]
        if len(pts) < 2:
            return None
        if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-7:
            return [{"command": "sketch.spline.fit_point", "params": {
                "points": pts[:-1], "periodic": True, "construction": cons}}]
        return [{"command": "sketch.spline.fit_point", "params": {"points": pts,
                                                                  "construction": cons}}]
    return None


def _section_at_height(profs, name, ctx, tag, emit=True):
    """A loft section of a sketch that holds curves off its plane, drawn on its own.

    Crosslink 17 Dec (schema 28 `z_mm`): Fusion lets one sketch hold curves at several heights
    above its plane (projected or intersected from elsewhere), and a loft can run from a region
    at one height to a region at another. The rebuild drew every curve flat in the plane: a
    loft section 300 mm up lay in the plane. The section's curves (those at the height its
    profiles lie at) are drawn in a sketch of their own, on the plane moved that far along its
    normal, and the section is found among that sketch's regions by area and centroid as any
    other. A sketch read before schema 28 has no heights and gets None, as does one whose
    curves at that height are not all drawn here. -> the section, its sketch's commands added
    to the step's own (ctx["out"]), or with emit False the section and those commands."""
    sk = (ctx.get("sketch_recs") or {}).get(name)
    curves = (sk or {}).get("curves") or []
    if not any(c.get("z_mm") or c.get("normal") for c in curves):
        return None                                     # nothing off the plane was recorded
    hs = [(p.get("centroid_raw") or p.get("centroid_model") or [0.0, 0.0, 0.0]) for p in profs]
    if any(len(c) < 3 for c in hs):
        return None
    h = hs[0][2]
    if any(abs(c[2] - h) > 1e-6 for c in hs):
        return None
    mine = []
    for c in curves:
        zs = _curve_heights(c)
        if zs and all(abs(z - h) <= 1e-6 for z in zs):
            mine.append(c)
    frame = plane_frame(sk)
    if not mine or not frame:
        return None
    xd, yd = frame["x_dir"], frame["y_dir"]
    n = _unit([xd[1] * yd[2] - xd[2] * yd[1], xd[2] * yd[0] - xd[0] * yd[2],
               xd[0] * yd[1] - xd[1] * yd[0]])
    if not n:
        return None
    spec = dict(frame, origin=[round(frame["origin"][i] + h * n[i], 9) for i in range(3)])
    key = "{} {} at {:g} mm".format(tag, name, round(h, 6))
    cmds = [{"command": "sketch.create", "params": {"plane": spec, "name": key}}]
    for c in mine:
        got = _flat_curve_cmd(c, mine)
        if got is None:
            return None
        cmds.extend(got)
    ctx.setdefault("sketch_cmds", {})[key] = cmds
    ctx.setdefault("curve_bounds", {})[key] = curve_bounds(mine)
    ctx.setdefault("fusion_frames", {})[key] = spec
    ctx.setdefault("target_profiles", {}).pop(key, None)
    idx = match_profiles([{"sketch": key, "area_mm2": p.get("area_mm2"),
                           "centroid_model": [c[0], c[1], 0.0]} for p, c in zip(profs, hs)], ctx)
    if not idx:
        return None
    if not emit:
        return {"sketch": key, "profiles": idx}, cmds
    ctx["out"].extend(cmds)
    return {"sketch": key, "profiles": idx}


def _loft_end_ways(ends, n):
    """Ways to give solid.loft Fusion's end conditions (schema 28 `loft_ends`) -> [{params}].

    Crosslink 17 Dec. Fusion's direction condition holds the loft at an angle to the section
    and with a weight; SolidCraft's loft meets the straight extrusion of an end section square
    (`continuity` g1) or turns the direction it leaves in by an angle against its own (`leave`,
    with `strength`). Which way Fusion counts its angle (from the section's normal or from its
    plane, and which side is positive) is not known, so each reading is a way of its own and
    the step's check decides: the ends whose angle is square to the section in that reading as
    g1, then the angle and weight as `leave`. [] where an end is neither free nor a direction."""
    first, last = 0, n - 1
    want = {}
    for e in ends or []:
        if not isinstance(e, dict) or e.get("index") not in (first, last):
            continue
        t = e.get("type")
        if t in (None, "LoftFreeEndCondition"):
            continue
        if t != "LoftDirectionEndCondition":
            return []
        a, w = e.get("angle"), e.get("weight")
        a = a.get("value") if isinstance(a, dict) else a
        w = w.get("value") if isinstance(w, dict) else w
        if not isinstance(a, (int, float)):
            return []
        want[e["index"]] = (math.degrees(a), float(w) if isinstance(w, (int, float)) else 1.0)
    if not want:
        return []
    ways = []
    for square in (lambda d: abs(d) < 1e-6, lambda d: abs(abs(d) - 90.0) < 1e-6):
        if all(square(d) for d, _ in want.values()):
            ways.append({"continuity": ["g1" if i in want else "g0" for i in (first, last)]})
    for turn in (lambda d: d, lambda d: -d, lambda d: 90.0 - d, lambda d: d - 90.0):
        leave = []
        for i in (first, last):
            if i not in want:
                leave.append(None)
                continue
            d, w = want[i]
            ang = round(turn(d), 9)
            if abs(ang) > 85.0 or not 0.0 < w < 3.0:
                leave = None
                break
            leave.append({"angle": ang, "strength": w})
        if leave and {"leave": leave} not in ways:
            ways.append({"leave": leave})
    return ways


def emit_loft(step, out, ctx):
    """A loft through two or more sections without rails: solid.loft through the same regions.
    Free ends as they are; Fusion's direction end conditions where schema 28 recorded their
    angle and weight (_loft_end_ways), else such a loft stays frozen."""
    x = _x(step)
    pr = x.get("props") or {}
    ins = x.get("inputs") or {}
    secs = (ins.get("loftSections") or pr.get("loftSections") or {})
    items = secs.get("items") or []
    if len(items) < 2 or secs.get("count", 0) > len(items):
        raise Skip("loft sections were not recorded")
    if pr.get("isSolid") is False:
        raise Skip("surface loft")
    if pr.get("isClosed"):
        raise Skip("closed loft")
    if ((pr.get("centerLineOrRails") or {}).get("count") or 0) > 0:
        raise Skip("loft with rails or a centerline")
    ends = None
    for it in items:
        ec = (it.get("endCondition") or {}).get("type")
        if ec not in (None, "LoftFreeEndCondition"):
            ends = _loft_end_ways(ins.get("loft_ends"), len(items))
            if not ends:
                raise Skip("loft end condition {} (its angle and weight were not recorded)".format(ec))
    mark = len(out)
    tag = str(step.get("name") or "Loft")
    sections = [_loft_section(it, ctx, tag) for it in sorted(items, key=lambda i: i.get("index", 0))]
    base = {"sections": sections, "operation": op_of(step)}
    if not ends:
        out.append({"command": "solid.loft", "params": base})
        return {"sections": len(sections)}
    drawn = list(out[mark:])                  # sections drawn at their heights, if any
    ways = [drawn + [{"command": "solid.loft", "params": dict(base, **w)}] for w in ends]
    out.append(ways[0][-1])
    detail = {"sections": len(sections), "end_conditions": len(ends)}
    if len(ways) > 1:
        detail["fallbacks"] = ways[1:]
    return detail


def _thread_face_ways(step, cyl, lo, hi, ctx, internal=None):
    """Points on the cylinder a thread was put on, as it stood before the thread: Fusion records
    the faces the thread made (its root is coaxial), so the face it started from is the latest
    coaxial cylinder an earlier step made over the same stretch of the axis. -> [(point, (a, b))]
    with (a, b) that face's stretch along the axis."""
    sf = cyl["surface"]
    o, ax = sf["origin"], _unit(sf["axis"])
    owner = cyl.get("body")
    k = max(range(3), key=lambda i: abs(ax[i]))
    perp = [0.0, 0.0, 0.0]
    perp[(k + 1) % 3] = 1.0
    ways = []
    for prev in reversed([p for p in ctx.get("timeline") or []
                          if (p.get("index") or 0) < (step.get("index") or 0)]):
        for f in ((prev.get("x") or {}).get("faces") or []):
            g = f.get("surface") or {}
            if g.get("type") != "Cylinder" or not g.get("radius_mm") or not f.get("bbox_mm"):
                continue
            if owner and f.get("body") != owner:
                continue      # a coaxial face of another body: the nut on a bolt
            if internal is not None and (g["radius_mm"] < sf["radius_mm"]) != bool(internal):
                continue      # a bolt's thread lies outside its root, a nut's inside
            d = [g["origin"][i] - o[i] for i in range(3)]
            off = [d[i] - _dot(d, ax) * ax[i] for i in range(3)]
            if abs(abs(_dot(_unit(g["axis"]), ax)) - 1.0) > 1e-6 or _dot(off, off) > 1e-6:
                continue
            a, b = f["bbox_mm"][0][k], f["bbox_mm"][1][k]
            if a > lo + 1e-3 or b < hi - 1e-3:
                continue
            pt = [o[i] + g["radius_mm"] * perp[i] for i in range(3)]
            pt[k] = 0.5 * (lo + hi)
            if not any(abs(w[0][i] - pt[i]) < 1e-9 for w in ways for i in range(3)):
                ways.append(([round(v, 9) for v in pt], (a, b)))
        if ways:
            break
    return ways


def _thread_exact_way(step, ctx, cyl, ti, pr, way, k, lo, hi, body, sketches):
    """Fusion's modelled thread as Fusion makes it, as commands, or None.

    Crosslink 16 Dec (c-diff). Fusion cuts a trapezoid: the crest at the major diameter (a
    hole's at the minor), the root flat at the minor (a hole's at the major), the flanks at the
    thread angle through the pitch diameter, where the groove is half a pitch wide; all three
    diameters are in the timeline (threadInfo, at the middle of the class). Over the threaded
    stretch the groove is cut between two planes square to the axis, also where the stretch
    ends inside the face. SolidCraft's thread cuts the basic profile, its root P/4 wide, which
    is 0.05 to 0.3 mm shallower than Fusion's: 2 to 4 % less groove, so the step did not match.
    Here the face is moved to the crest as both do, the trapezoid is swept round the axis
    (solid.coil of a sketched section, a pitch beyond each end), kept to the stretch by a
    cylinder and cut from the body. The groove's phase is read from Fusion's flank faces where
    they tell it, so a bolt and its nut still fit."""
    if not body:
        return None
    try:
        P = float(ti["threadPitch"]) * 10.0
        dmaj, dmin = float(ti["majorDiameter"]) * 10.0, float(ti["minorDiameter"]) * 10.0
        dp = float(ti["pitchDiameter"]) * 10.0
        ang = float(ti.get("threadAngle") or 60.0)
    except (KeyError, TypeError, ValueError):
        return None
    if not (P > 0 and dmaj > dp > dmin > 0 and 0 < ang < 180) or hi - lo < 1e-6:
        return None
    internal = bool(ti.get("isInternal"))
    t = math.tan(math.radians(ang / 2.0))
    rmaj, rmin, rp = dmaj / 2.0, dmin / 2.0, dp / 2.0
    if internal:
        r_root, r_crest = rmaj, rmin

        def w(r):
            return P / 2.0 + 2.0 * (rp - r) * t
    else:
        r_root, r_crest = rmin, rmaj

        def w(r):
            return P / 2.0 + 2.0 * (r - rp) * t
    if w(r_root) < 1e-4 or P - w(r_crest) < 1e-4:
        return None       # no flat root or crest: not the trapezoid read here
    # the section runs a little past the crest into the air, still narrower than a pitch
    ext = 0.4 * (P - w(r_crest)) / (2.0 * t)
    r_e = r_crest - ext if internal else r_crest + ext
    if r_e <= 0:
        return None
    sf = cyl["surface"]
    ek = [0.0, 0.0, 0.0]
    ek[k] = 1.0
    er = [0.0, 0.0, 0.0]
    er[(k + 1) % 3] = 1.0
    et = [ek[1] * er[2] - ek[2] * er[1], ek[2] * er[0] - ek[0] * er[2], ek[0] * er[1] - ek[1] * er[0]]
    c = list(sf["origin"])
    c[k] = 0.0
    hand = -1.0 if pr.get("isRightHanded") is False else 1.0
    # where the face stands now: an earlier modelled thread on it moved it to that one's crest
    pt, (a, b) = way
    r_now = math.sqrt(sum((pt[i] - c[i]) ** 2 for i in range(3) if i != k))
    for prev in reversed([p for p in ctx.get("timeline") or []
                          if (p.get("index") or 0) < (step.get("index") or 0)]):
        px = prev.get("x") or {}
        pfaces = px.get("faces") or []
        if any((f.get("surface") or {}).get("type") == "Cylinder"
               and abs(((f.get("surface") or {}).get("radius_mm") or 0) - r_now) < 1e-6
               and f.get("body") == cyl.get("body") for f in pfaces):
            break         # the step that made the face as found
        pti = (px.get("props") or {}).get("threadInfo") or {}
        if prev.get("entity") != "ThreadFeature" or not (px.get("props") or {}).get("isModeled"):
            continue
        pc = [f for f in pfaces if (f.get("surface") or {}).get("type") == "Cylinder"
              and f.get("body") == cyl.get("body") and f.get("bbox_mm")]
        if len(pc) != 1 or bool(pti.get("isInternal")) != internal:
            continue
        g = pc[0]["surface"]
        off = [g["origin"][i] - sf["origin"][i] for i in range(3) if i != k]
        if abs(abs(_unit(g["axis"])[k]) - 1.0) > 1e-6 or sum(v * v for v in off) > 1e-6:
            continue
        if pc[0]["bbox_mm"][1][k] < a + 1e-3 or pc[0]["bbox_mm"][0][k] > b - 1e-3:
            continue
        try:
            r_now = float(pti["minorDiameter" if internal else "majorDiameter"]) * 5.0
        except (KeyError, TypeError, ValueError):
            return None
        break
    # the phase: the groove's middle at angle 0 (along er), from a point on each flank
    v0, cands = None, []
    for f in _x(step).get("faces") or []:
        if (f.get("surface") or {}).get("type") != "NurbsSurface" or not f.get("point"):
            continue
        p = [f["point"][i] - c[i] for i in range(3)]
        r = math.hypot(_dot(p, er), _dot(p, et))
        if not (min(r_root, r_crest) - 1e-3 <= r <= max(r_root, r_crest) + 1e-3):
            continue
        th = math.atan2(_dot(p, et), _dot(p, er))
        cands.append([(p[k] + s * w(r) / 2.0 - hand * P * th / (2 * math.pi)) % P for s in (1, -1)])
    if len(cands) >= 2:
        for u in cands[0]:
            if all(any(min(abs(u - v) % P, P - abs(u - v) % P) < 1e-3 for v in cs) for cs in cands[1:]):
                v0 = u
                break
    if v0 is None:
        v0 = lo % P
    start = v0 + math.floor((lo - P - v0) / P) * P
    turns = math.ceil((hi + P - start) / P)
    sec = [[r_root, start - w(r_root) / 2.0], [r_e, start - w(r_e) / 2.0],
           [r_e, start + w(r_e) / 2.0], [r_root, start + w(r_root) / 2.0]]
    sec.append(sec[0])
    name = "thread groove {}".format(step.get("index"))
    cmds = []
    d = (r_now - r_crest) if internal else (r_crest - r_now)
    if abs(d) > 1e-6:
        cmds.append({"command": "solid.offset_face", "params": {
            "faces": [[round(v, 9) for v in pt]], "distance": round(d, 9), "body": body}})
    cmds += [
        {"command": "sketch.create", "params": {"plane": {
            "origin": [round(v, 9) for v in c], "x_dir": er, "y_dir": ek}}},
        {"command": "sketch.line", "params": {"points": [[round(u, 9), round(v, 9)] for u, v in sec]}},
        {"command": "solid.coil", "params": {
            "sketch": "Sketch{}".format(sketches + 1),
            "axis": ek, "base": [round(v, 9) for v in c], "pitch": round(P, 9),
            "height": round(turns * P, 9), "clockwise": hand < 0,
            "operation": "new", "body_name": name}},
        {"command": "solid.cylinder", "params": {
            "radius": round(max(r_root, r_e, r_crest, r_now) + 1.0, 6), "height": round(hi - lo, 9),
            "base": [round(c[i] + (lo if i == k else 0.0), 9) for i in range(3)], "axis": ek,
            "operation": "intersect", "targets": [name]}},
        {"command": "solid.combine", "params": {"target": body, "tools": [name], "operation": "cut"}},
    ]
    return cmds


def emit_thread(step, out, ctx):
    """A modelled (or cosmetic) ISO metric thread: solid.thread with Fusion's designation and
    class, on the cylinder it was put on. SolidCraft cuts the thread service's profile at the
    middle of the class, as Fusion does; its root is not Fusion's to the hundredth of a
    millimetre, so the step is checked against Fusion's bodies like any other."""
    x = _x(step)
    pr = x.get("props") or {}
    ti = pr.get("threadInfo") or {}
    if ti.get("threadType") != "ISO Metric profile" or not ti.get("threadDesignation"):
        raise Skip("thread of type {} is not translated yet".format(ti.get("threadType")))
    if ti.get("isTapered"):
        raise Skip("tapered thread")
    cyls = [f for f in x.get("faces") or [] if (f.get("surface") or {}).get("type") == "Cylinder"
            and (f.get("surface") or {}).get("axis") and f.get("bbox_mm")]
    if len(cyls) != 1 or x.get("body_count") != 1:
        raise Skip("thread faces were not recorded as one root cylinder on one body")
    ax = _unit(cyls[0]["surface"]["axis"])
    k = max(range(3), key=lambda i: abs(ax[i]))
    if abs(abs(ax[k]) - 1.0) > 1e-9:
        raise Skip("thread axis is not along a world axis")
    lo = min(f["bbox_mm"][0][k] for f in x["faces"])
    hi = max(f["bbox_mm"][1][k] for f in x["faces"])
    ways = _thread_face_ways(step, cyls[0], lo, hi, ctx, ti.get("isInternal"))
    if not ways:
        raise Skip("the cylinder the thread was put on was not recorded by an earlier step")
    base = {"designation": ti["threadDesignation"], "modeled": bool(pr.get("isModeled"))}
    if ti.get("threadClass"):
        base["class"] = ti["threadClass"]
    if pr.get("isRightHanded") is False:
        base["hand"] = "left"
    body = _only_body(step, ctx)
    cmds = []
    for pt, (a, b) in ways:
        params = dict(base)
        if body:
            params["faces"] = [{"body": body, "point": pt}]
        else:
            params["face"] = pt
        if not pr.get("isFullLength"):
            length = expr(pr.get("threadLength")) if isinstance(pr.get("threadLength"), dict) \
                else _unwrap(pr.get("threadLength"))
            if not length:
                raise Skip("thread length was not recorded")
            params["length"] = length
            offs = pr.get("threadOffset")
            offs = _unwrap(offs) if isinstance(offs, dict) and offs.get("value") else None
            if offs:
                params["offset"] = offs
            # the end it starts at: the end of the face that the threaded stretch reaches
            # (both: the thread runs the whole face, and either end gives the same thread)
            at_lo, at_hi = abs(lo - a) < 1e-3, abs(hi - b) < 1e-3
            if not at_lo and not at_hi:
                raise Skip("cannot tell which end of the face the thread starts at")
            if at_lo != at_hi:
                end = list(pt)
                end[k] = a if at_lo else b
                params["from"] = [round(v, 9) for v in end]
        cmds.append({"command": "solid.thread", "params": params})
    out.append(cmds[0])
    detail = {"designation": ti["threadDesignation"], "modeled": base["modeled"]}
    ways_cmds = [[c] for c in cmds]
    if base["modeled"]:
        # Fusion's own groove, built from its diameters, after SolidCraft's thread (whose
        # groove is shallower: it matches only where that hides in a large change)
        exact = _thread_exact_way(step, ctx, cyls[0], ti, pr, ways[0], k, lo, hi, body,
                                  sum(1 for c in out[:-1] if c.get("command") == "sketch.create"))
        if exact:
            ways_cmds.append(exact)
            cmds.append(exact)
    if len(ways_cmds) > 1:
        detail["fallbacks"] = ways_cmds[1:]
    if base["modeled"]:
        # SolidCraft's groove (flat root P/4 wide) takes 2 to 3 % less than Fusion's rounded
        # one: on a large body that hides in the body's volume, and a design with several
        # threads then drifts off Fusion's at the end. The step's own change must match.
        detail["strict_ways"] = list(range(len(cmds)))
    return detail


def emit_pipe(step, out, ctx):
    """A pipe along sketch curves, round, over the whole path: solid.pipe along the same curves
    with Fusion's diameter and, for a hollow one, its wall."""
    x = _x(step)
    pr = x.get("props") or {}
    path = (x.get("inputs") or {}).get("path") or {}
    items = path.get("items") or []
    if not items or path.get("count", 0) > len(items):
        raise Skip("pipe path was not recorded")
    if pr.get("sectionType") not in (0, None):
        raise Skip("pipe section of type {} is not round".format(pr.get("sectionType")))
    dist = pr.get("distanceOne")
    if not isinstance(dist, dict) or abs((dist.get("value") or 0.0) - 1.0) > 1e-9:
        raise Skip("pipe runs along part of its path only")
    ents = [it.get("entity") or {} for it in items]
    sketches = {e.get("sketch") for e in ents}
    if any(e.get("_") != "sketch_entity" or not e.get("token") for e in ents) or len(sketches) != 1:
        raise Skip("pipe path is not curves of one sketch")
    name = sketches.pop()
    if name not in ctx["sketches"]:
        raise Skip("needs sketch {}, which was not translated".format(name))
    ids = (ctx.get("curve_ids") or {}).get(name) or {}
    curves = [ids.get(e["token"]) for e in ents]
    if not all(curves):
        raise Skip("a curve of the pipe's path is not in the rebuilt sketch")
    size = pr.get("sectionSize")
    if not isinstance(size, dict) or not size.get("expression"):
        raise Skip("pipe size was not recorded")
    params = {"path_sketch": (ctx.get("sc_sketch") or {}).get(name), "path": curves,
              "diameter": size["expression"], "operation": op_of(step)}
    if pr.get("isHollow"):
        wall = pr.get("sectionThickness")
        if not isinstance(wall, dict) or not wall.get("expression"):
            raise Skip("hollow pipe's wall was not recorded")
        params["wall"] = wall["expression"]
    out.append({"command": "solid.pipe", "params": params})
    return {"path": len(curves)}


def _path_params(path, ctx, what):
    """A Fusion path (a chain of sketch curves or of body edges) -> the path parameters of
    solid.sweep / solid.pattern.path: {path_sketch, path} or {path_body, path_edges}."""
    items = (path or {}).get("items") or []
    if not items or (path.get("count") or 0) > len(items):
        raise Skip("{} path was not recorded".format(what))
    ents = [it.get("entity") or {} for it in items]
    kinds = {e.get("_") for e in ents}
    if kinds == {"edge"}:
        edges = [e.get("edge") or {} for e in ents]
        owners = {e.get("body") for e in edges}
        if len(owners) != 1 or None in owners or not all(e.get("point") for e in edges):
            raise Skip("{} path is not edges of one body".format(what))
        return {"path_body": sc_body(owners.pop(), ctx), "path_edges": [e["point"] for e in edges]}
    if kinds == {"sketch_entity"}:
        sketches = {e.get("sketch") for e in ents}
        if len(sketches) != 1 or not all(e.get("token") for e in ents):
            raise Skip("{} path is not curves of one sketch".format(what))
        name = sketches.pop()
        if name not in ctx["sketches"]:
            raise Skip("needs sketch {}, which was not translated".format(name))
        ids = (ctx.get("curve_ids") or {}).get(name) or {}
        curves = [ids.get(e["token"]) for e in ents]
        if not all(curves):
            raise Skip("a curve of the {} path is not in the rebuilt sketch".format(what))
        return {"path_sketch": (ctx.get("sc_sketch") or {}).get(name), "path": curves}
    raise Skip("{} path of {} is not translated yet".format(what, "/".join(sorted(str(k) for k in kinds))))


def emit_sweep(step, out, ctx):
    """A solid sweep of sketch profiles along a path of sketch curves or body edges, without
    guide rail or surface: solid.sweep with the same profiles and path, the profile square to
    the path (Fusion's perpendicular orientation) or moved without turning (parallel), and
    Fusion's twist. Fusion's taper has no SolidCraft counterpart and stays frozen."""
    x = _x(step)
    pr = x.get("props") or {}
    if pr.get("isSolid") is False:
        raise Skip("surface sweep")
    if pr.get("guideRail") is not None or ((pr.get("guideSurfaces") or {}).get("count") or 0):
        raise Skip("sweep with a guide rail or guide surfaces")
    for k in ("distanceOne", "distanceTwo"):
        v = pr.get(k)
        if isinstance(v, dict) and v.get("value") is not None and abs(v["value"] - 1.0) > 1e-9:
            raise Skip("sweep runs along part of its path only")
    taper = _unwrap(pr.get("taperAngle"))
    if (pr.get("taperAngle") or {}).get("value") not in (None, 0, 0.0):
        raise Skip("tapered sweep ({})".format(taper))
    if not step.get("profiles"):
        raise Skip("sweep profile was not recorded (a face or a text)")
    params = _path_params((x.get("inputs") or {}).get("path") or pr.get("path"), ctx, "sweep")
    ctx.pop("use_sketch", None)
    profs = profiles_param(step, ctx)
    sk = ctx.pop("use_sketch", None) or (ctx.get("sc_sketch") or {}).get(
        (step.get("profiles") or [{}])[0].get("sketch"))
    params.update({"sketch": sk, "operation": op_of(step)})
    if profs:
        params["profiles"] = profs
    orient = pr.get("orientation")
    if orient == 0:
        params["orientation"] = "parallel"
    elif orient not in (1, None):
        raise Skip("sweep orientation {} is not translated yet".format(orient))
    tw = pr.get("twistAngle") or {}
    if tw.get("value") not in (None, 0, 0.0):
        params["twist"] = _unwrap(tw)
    out.append({"command": "solid.sweep", "params": params})
    return {"path": len(params.get("path_edges") or params.get("path") or [])}


def _seed_face_points(step, ctx):
    """Points on the faces the features a pattern repeats made, and on the faces the pattern
    made (its copies): (seed points, copy points), or None where they were not all recorded."""
    x = step.get("x") or {}
    made = [f.get("point") for f in x.get("faces") or [] if f.get("point")]
    if not made or len(made) != x.get("face_count"):
        return None
    names = [it.get("name") for it in ((x.get("inputs") or {}).get("inputEntities") or {}).get(
        "items") or []]
    seeds = [s for s in ctx.get("timeline") or [] if s.get("name") in names
             and (s.get("index") or 0) < (step.get("index") or 0)]
    if not names or len(seeds) != len(names):
        return None
    pts = [f.get("point") for s in seeds for f in (s.get("x") or {}).get("faces") or []
           if f.get("point")]
    return (pts, made) if pts else None


def emit_path_pattern(step, out, ctx):
    """A pattern of features along one straight edge: solid.pattern.path along the same edge.

    Fusion measures along the path from its start, run the other way when the pattern is
    flipped: the original sits at the start point (a fraction of the edge) and the last copy
    at the pattern's distance (an extent), the copies evenly between; or the distance is the
    spacing. That reading is checked against the faces the copies made, which must be the
    original's faces moved along the edge by each copy's offset; otherwise the step stays
    frozen. SolidCraft runs the path from the edge's end nearest the point given for it, so
    the point is put near the end Fusion runs from."""
    x = _x(step)
    pr = x.get("props") or {}
    params = _pattern_subject(x, ctx)
    if "features" not in params:
        raise Skip("path pattern of bodies is not translated yet")
    if pr.get("isSymmetric"):
        raise Skip("symmetric path pattern is not translated yet")
    if (pr.get("suppressedElementsIds") or {}).get("count"):
        raise Skip("path pattern with copies switched off")
    path = (x.get("inputs") or {}).get("path") or pr.get("path") or {}
    items = path.get("items") or []
    edge = ((items[0].get("entity") or {}).get("edge") or {}) if len(items) == 1 else {}
    if path.get("count") != 1 or edge.get("curve") != "Line3D" or len(edge.get("ends") or []) != 2:
        raise Skip("path pattern along a path other than one straight edge is not translated yet")
    a, b = edge["ends"]
    if items[0].get("isOpposedToEntity"):
        a, b = b, a
    frac = pr.get("startPoint")
    if not isinstance(frac, (int, float)):
        raise Skip("path pattern start point was not recorded")
    if pr.get("isFlipDirection"):
        a, b, frac = b, a, 1.0 - frac
    length = math.dist(a, b)
    u = [(b[i] - a[i]) / length for i in range(3)] if length > 1e-9 else None
    count_e, dist = _count_of(pr.get("quantity")), pr.get("distance") or {}
    count = int(round(float((pr.get("quantity") or {}).get("value") or 0)))
    if not u or count < 2 or dist.get("value") is None or not dist.get("expression"):
        raise Skip("path pattern quantity or distance was not recorded")
    s0 = frac * length
    extent = pr.get("patternDistanceType") == 0
    spacing = (dist["value"] * 10.0 - s0) / (count - 1) if extent else dist["value"] * 10.0
    seen = _seed_face_points(step, ctx)
    if not seen:
        raise Skip("path pattern: the faces of the original or the copies were not recorded")
    pts, made = seen
    for k in range(1, count):
        off = [u[i] * k * spacing for i in range(3)]
        if not any(max(abs(p[i] + off[i] - q[i]) for i in range(3)) < 1e-3 for p in pts for q in made):
            raise Skip("path pattern copy {} is not where the path's reading puts it".format(k + 1))
    params.update({"path_body": sc_body(edge.get("body"), ctx),
                   "path_edges": [[a[i] + 0.25 * (b[i] - a[i]) for i in range(3)]],
                   "count": count_e, "start_fraction": round(frac, 12)})
    if extent:
        params["distance"] = "({}) - {} mm".format(dist["expression"], round(s0, 9))
    else:
        params["spacing"] = dist["expression"]
    if pr.get("isOrientationAlongPath"):
        params["orientation"] = "path"
    out.append({"command": "solid.pattern.path", "params": params})
    return {"pattern": "features"}


def _contour_chain(sk):
    """The curve of a sketch that is not construction, when it is the only one and an open line
    or arc -> ([curve], start point, end point), else None. Several curves would need their
    order and tangency checked (a sharp corner is a bend of the rule's radius, not recorded),
    which no design has asked for yet."""
    cs = [c for c in sk.get("curves") or [] if not c.get("construction")]
    if len(cs) != 1 or cs[0].get("type") not in ("line", "arc") or not cs[0].get("start") \
            or not cs[0].get("end") or not cs[0].get("token"):
        return None
    c = cs[0]
    if math.dist(c["start"], c["end"]) < 1e-6:
        return None                       # a closed curve is no contour
    return cs, c["start"], c["end"]


def emit_flange(step, out, ctx):
    """A contour flange (sheet metal) on one open line or arc: sheet.flange of type contour on
    the same curve, as far as Fusion's distance, its way (one side, the other, symmetric).

    Fusion's sheet metal rule is not in the timeline, and neither is the flange's profile. The
    profile is the curve of the last sketch before the step, when that sketch holds one curve
    that is not construction; the thickness is read off the flange's own faces: an end of the
    contour is a face thickness by height across. A rule of that thickness is made for it (its
    K-factor and radius stay SolidCraft's: the folded shape does not depend on them). Which side
    of the curve the material lies on is not recorded either: the one side and then the other
    are tried. Edge flanges (their edges are not recorded) stay frozen."""
    x = _x(step)
    pr = x.get("props") or {}
    df = pr.get("definition") or {}
    if df.get("type") != "ContourFlangeFeatureDefinition":
        raise Skip("{} is not translated yet (its edges are not recorded)".format(
            df.get("type") or "this flange"))
    dist = df.get("distance") or {}
    if not dist.get("expression"):
        raise Skip("flange distance was not recorded")
    if (df.get("profiles") or {}).get("count") != 1:
        raise Skip("contour flange of several profiles")
    prev = [s for s in ctx.get("timeline") or [] if (s.get("index") or 0) < (step.get("index") or 0)
            and s.get("entity") == "Sketch" and not s.get("suppressed")]
    if not prev or not prev[-1].get("sketch"):
        raise Skip("contour flange without a sketch before it")
    sk = prev[-1]["sketch"]
    name = sk.get("name") or prev[-1].get("name")
    if name not in ctx["sketches"]:
        raise Skip("needs sketch {}, which was not translated".format(name))
    chain = _contour_chain(sk)
    frame = (ctx.get("fusion_frames") or {}).get(name)
    if not chain or not frame:
        raise Skip("the contour flange's profile is not one open curve of the sketch before it")
    cs, p0, p1 = chain
    ids = (ctx.get("curve_ids") or {}).get(name) or {}
    curves = [ids.get(c["token"]) for c in cs]
    if not all(curves):
        raise Skip("a curve of the contour is not in the rebuilt sketch")
    o, xd, yd = frame["origin"], frame["x_dir"], frame["y_dir"]
    n = [xd[1] * yd[2] - xd[2] * yd[1], xd[2] * yd[0] - xd[0] * yd[2], xd[0] * yd[1] - xd[1] * yd[0]]

    def world(q):
        return [o[i] + q[0] * xd[i] + q[1] * yd[i] for i in range(3)]

    def tangent(c, q):
        if c["type"] == "line":
            d = [c["end"][0] - c["start"][0], c["end"][1] - c["start"][1]]
        else:
            r = [q[0] - c["center"][0], q[1] - c["center"][1]]
            d = [-r[1], r[0]]
        t = [d[0] * xd[i] + d[1] * yd[i] for i in range(3)]
        m = math.sqrt(sum(v * v for v in t)) or 1.0
        return [v / m for v in t]
    # The thickness: a face at an end of the contour, square to the curve there.
    thick = []
    for q in (p0, p1):
        P, T = world(q), tangent(cs[0], q)
        for f in x.get("faces") or []:
            s, bb = f.get("surface") or {}, f.get("bbox_mm")
            if s.get("type") != "Plane" or not bb or not f.get("area_mm2") or not s.get("normal"):
                continue
            nv = s["normal"]
            if abs(abs(sum(nv[i] * T[i] for i in range(3))) - 1.0) > 1e-6:
                continue
            if abs(sum((P[i] - s["origin"][i]) * nv[i] for i in range(3))) > 1e-4:
                continue
            if any(P[i] < bb[0][i] - 1e-4 or P[i] > bb[1][i] + 1e-4 for i in range(3)):
                continue
            corners = [[bb[a][0], bb[b][1], bb[c][2]] for a in (0, 1) for b in (0, 1) for c in (0, 1)]
            h = [sum(p[i] * n[i] for i in range(3)) for p in corners]
            height = max(h) - min(h)
            if height > 1e-6:
                thick.append(f["area_mm2"] / height)
    if not thick or max(thick) - min(thick) > 1e-4 * max(thick):
        raise Skip("the sheet's thickness could not be read off the flange's faces")
    t = round(sum(thick) / len(thick), 6)
    rule = "Fusion {} mm".format(t)
    params = {"type": "contour", "sketch": (ctx.get("sc_sketch") or {}).get(name), "curves": curves,
              "distance": dist["expression"], "rule": rule}
    direction = df.get("direction")
    if direction == 1:
        params["reverse"] = True
    elif direction == 2:
        params["symmetric"] = True
    elif direction not in (0, None):
        raise Skip("contour flange direction {} is not translated yet".format(direction))
    mk = {"command": "sheet.manage_rules", "params": {"name": rule, "thickness": "{} mm".format(t)}}
    out.extend([mk, {"command": "sheet.flange", "params": params}])
    other = [mk, {"command": "sheet.flange", "params": dict(params, flip=True)}]
    return {"sheet_thickness_mm": t, "fallbacks": [other]}


def emit_joint(step, out, ctx):
    """A joint or motion link: in the model it only places components. Where no body moved the
    step is carried (the model is the same; the joint itself is not rebuilt); where the bodies
    of a component moved, they are moved by the one rigid motion that fits, as for a Snapshot."""
    return emit_snapshot(step, out, ctx)


def _import_name(step, k=0):
    """A name of its own for the component an import makes. Left alone it is named after the
    file's product, which is the design or one of its components: several imports then share a
    name with each other and with the components the script creates (Skadis Tray: "ambiguous
    component", 7 matches)."""
    return "{} (Fusion state, step {}{})".format(step.get("name") or "import", step.get("index"),
                                                  "" if not k else ", part {}".format(k + 1))


def state_files(st, src_dir):
    """The STEP files that hold a recorded state: the export itself, unless Fusion left every
    body out of it (one design: 14 of 14, the file is an empty shell), and the file with the
    bodies written from their copies."""
    paths = []
    main = os.path.join(src_dir or "", st.get("file") or "")
    all_missing = st.get("missing") and len(st["missing"]) >= len(st.get("bodies") or [])
    if st.get("file") and os.path.exists(main) and not all_missing:
        paths.append(main)
    extra = os.path.join(src_dir or "", st.get("extra_file") or "")
    if st.get("extra_file") and os.path.exists(extra):
        paths.append(extra)
    return paths


def emit_state_step(step, out, ctx):
    """Crosslink 2026-11-15: bodies that came into Fusion from outside (base feature, derive).

    There is no recipe for them, so the extractor (schema 19) wrote the model as it stood right
    after the step as a STEP file. As the first modelling step that file is the imported bodies
    and nothing else, and it goes in as SolidCraft's Import base feature. Later in a timeline
    the file also holds everything built before it, and inserting it would double those bodies.
    """
    st = step.get("state_step") or {}
    if not st.get("file"):
        raise Skip("no exported state for this imported body ({})".format(
            st.get("error") or "extracted before schema 19"))
    if (st.get("bodies") == [] and step.get("bodies_after") == [] and not st.get("extra_file")
            and not step.get("mesh_files") and not step.get("meshes_after")):
        # 1 Jan: a base feature with nothing in it. Fusion wrote a STEP file without a solid, which
        # SolidCraft refuses; Fusion had no body after the step either, so there is nothing to import.
        return {"carried": True, "empty_base": True}
    path = os.path.join(ctx.get("src_dir") or "", st["file"])
    if not os.path.exists(path):
        raise Skip("exported state file {} is missing".format(st["file"]))
    detail = {"state_step": st["file"]}
    if ctx.get("fusion_bodies") and st.get("scope") not in ("feature", "changed"):
        # The file holds the whole model, not only the import (schema 19 files, and derive
        # steps, which do not name their bodies). With the engine at hand the doubles are
        # taken out again right after the insert; without it the step cannot be trusted.
        if not ctx.get("cli"):
            raise Skip("imported body arrives after other bodies; the exported state holds those too")
        detail["drop_doubles"] = True
    # Schema 22: bodies Fusion left out of that file are in a second one, written from copies.
    mark = len(out)
    for k, one in enumerate(state_files(st, ctx.get("src_dir"))):
        out.append({"command": "file.insert_step", "params": {
            "path": one, "name": _import_name(step, k)}})
    if STEP_READER:
        detail["fallback"] = list(out[mark:])
        out[mark:] = _with_reader(out[mark:], STEP_READER)
    if st.get("extra_file"):
        detail["extra_file"] = st["extra_file"]
    return detail


def stl_extent(path):
    """Largest extent of an STL's bounding box in the file's own units, or None."""
    import struct
    try:
        size = os.path.getsize(path)
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        with open(path, "rb") as fh:
            head = fh.read(84)
            n = struct.unpack("<I", head[80:84])[0] if len(head) == 84 else 0
            if len(head) == 84 and size == 84 + n * 50 and n:
                for _ in range(n):
                    rec = fh.read(50)
                    v = struct.unpack("<12f", rec[:48])
                    for q in (v[3:6], v[6:9], v[9:12]):
                        for k in range(3):
                            lo[k] = min(lo[k], q[k])
                            hi[k] = max(hi[k], q[k])
            else:
                fh.seek(0)
                for line in fh.read().decode("ascii", "replace").splitlines():
                    w = line.split()
                    if len(w) == 4 and w[0] == "vertex":
                        for k in range(3):
                            lo[k] = min(lo[k], float(w[k + 1]))
                            hi[k] = max(hi[k], float(w[k + 1]))
        ext = max(hi[k] - lo[k] for k in range(3))
        return ext if ext == ext and ext not in (float("inf"), float("-inf")) else None
    except Exception:
        return None


def emit_untyped(step, out, ctx):
    """A step Fusion's API gives no type ("Feature"). A mesh import (schema 22 writes the mesh
    as a file) goes in as a mesh body; anything else has nothing to translate from."""
    files = [m for m in step.get("mesh_files") or [] if m.get("file")]
    if not files:
        moved = _untyped_translation(step, out, ctx)
        if moved is not None:
            return moved
        raise Skip("no mapping for Feature yet")
    for m in files:
        path = os.path.join(ctx.get("src_dir") or "", m["file"])
        if not os.path.exists(path):
            raise Skip("mesh file {} is missing".format(m["file"]))
        params = {"path": path}
        want = m.get("extent_mm")
        got = stl_extent(path) if path.lower().endswith(".stl") else None
        if want and got:
            # which unit the file is written in: the one that gives the mesh its size in Fusion
            unit = min((("mm", 1.0), ("cm", 10.0), ("m", 1000.0), ("in", 25.4)),
                       key=lambda u: abs(got * u[1] - want))
            if abs(got * unit[1] - want) > 0.01 * want + 0.01:
                raise Skip("mesh file {} does not have the size the mesh had in Fusion".format(m["file"]))
            params["units"] = unit[0]
        out.append({"command": "file.insert_mesh", "params": params})
    return {"meshes": len(files)}


def _face_has_point(f, p, tol):
    """Does the face (a model.faces record) carry the point on its surface? Planes, cylinders and
    spheres only; any other surface answers False."""
    if f.get("plane_normal") and f.get("point"):
        n, q = f["plane_normal"], f["point"]
        return abs(_dot([p[k] - q[k] for k in range(3)], n)) <= tol
    cyl = f.get("cylinder")
    if cyl and cyl.get("axis") and cyl.get("origin") and cyl.get("radius"):
        a, o = cyl["axis"], cyl["origin"]
        d = [p[k] - o[k] for k in range(3)]
        t = _dot(d, a) / max(_dot(a, a), 1e-12)
        r = math.sqrt(max(_dot(d, d) - t * t * _dot(a, a), 0.0))
        return abs(r - cyl["radius"]) <= tol
    sph = f.get("sphere")
    if sph and sph.get("center") and sph.get("radius"):
        d = [p[k] - sph["center"][k] for k in range(3)]
        return abs(math.sqrt(_dot(d, d)) - sph["radius"]) <= tol
    return False


def _untyped_translation(step, out, ctx):
    """20 Dec: a step Fusion's API gives no type that moved whole bodies and nothing else.

    Fusion's Move with faces picked instead of bodies is such a step ("Move Face"); with every
    face of a body picked (a sphere has one), it carries the body along unchanged. What the step
    did is read off Fusion's bodies before and after it: each body it changed has after it the
    same volume, area, face count and extent size as before, its extent shifted by one vector.
    The faces Fusion names as the step's own must lie, shifted back by that vector, on faces of
    the same kind of the rebuilt body before the step (a turn that leaves the extent in place
    is not taken for a shift). It is then written as a move of those bodies by that vector, and
    checked after the step like any other. -> detail, or None where any of that does not hold."""
    cli, x = ctx.get("cli"), _x(step)
    before, after = ctx.get("fusion_bodies"), step.get("bodies_after")
    if not cli or not isinstance(after, list) or not before or ctx.get("built") is None:
        return None
    after = _without_lost([b for b in after if b.get("solid") is not False])
    if len(after) != len(before):
        return None
    old = list(before)
    new = []
    for b in after:
        same = next((k for k, a in enumerate(old) if a.get("name") == b.get("name")
                     and _sig(a) == _sig(b)), None)
        if same is None:
            new.append(b)
        else:
            old.pop(same)
    if not new or len(new) != len(old):
        return None
    moves = []
    for b in new:
        hits = [a for a in old if a.get("name") == b.get("name")]
        if len(hits) != 1:
            return None
        a = hits[0]
        ba, bb = a.get("bbox_mm"), b.get("bbox_mm")
        if not ba or not bb or a.get("faces") != b.get("faces"):
            return None
        size = max(max(ba[1][k] - ba[0][k] for k in range(3)), 1e-6)
        tol = 1e-6 * size + 1e-6
        if abs((a.get("volume_mm3") or 0) - (b.get("volume_mm3") or 0)) > 1e-6 * max(a.get("volume_mm3") or 0, 1.0) \
                or abs((a.get("area_mm2") or 0) - (b.get("area_mm2") or 0)) > 1e-6 * max(a.get("area_mm2") or 0, 1.0):
            return None
        t = [bb[0][k] - ba[0][k] for k in range(3)]
        if any(abs((bb[1][k] - ba[1][k]) - t[k]) > tol for k in range(3)) or max(abs(v) for v in t) <= tol:
            return None
        moves.append((a, [round(v, 9) for v in t], tol))
    # the step's own faces, shifted back, on the rebuilt bodies before the step
    own = [f for f in x.get("faces") or [] if f.get("point")]
    if not own or len(x.get("bodies") or []) != len(moves):
        return None
    sc_of = {}
    for a, t, tol in moves:
        names = _sc_bodies_by_shape([a], ctx)
        if not names or len(names[0]) != 1:
            return None
        sc_of[id(a)] = names[0][0]
    res, err = _cli_json(cli, ["run", "--results"], list(out) + [
        {"command": "model.faces", "params": {"body": sc_of[id(a)]}} for a, _t, _tol in moves])
    if err or not isinstance(res, list) or len(res) < len(moves):
        return None
    faces_of = {sc_of[id(a)]: (r or {}).get("faces") or [] for (a, _t, _tol), r in zip(moves, res[-len(moves):])}
    for f in own:
        mv = [m for m in moves if m[0].get("name") == f.get("body")]
        if len(mv) != 1:
            return None
        a, t, tol = mv[0]
        p = [f["point"][k] - t[k] for k in range(3)]
        kind = str((f.get("surface") or {}).get("type") or "").lower()
        if not any(g.get("surface_type") == kind and _face_has_point(g, p, max(tol, 1e-5))
                   for g in faces_of.get(sc_of[id(a)]) or []):
            return None
    for a, t, _tol in moves:
        out.append({"command": "solid.move", "params": {
            "bodies": [sc_of[id(a)]],
            "matrix": [1.0, 0.0, 0.0, t[0], 0.0, 1.0, 0.0, t[1], 0.0, 0.0, 1.0, t[2], 0.0, 0.0, 0.0, 1.0]}})
    return {"bodies": [a.get("name") for a, _t, _tol in moves], "moved_whole": [t for _a, t, _tol in moves]}


def emit_carried(step, out, ctx):
    """Construction planes, axes and points: no command of their own. The features that use
    them (sketches, mirrors, splits) carry the geometry itself, so the model is the same; what
    is lost is the named object to edit. Reported as `carried`, not as translated."""
    return {"carried": True}


def _body_state(bodies):
    """Fusion's bodies as a comparable list: name, volume, extent and face count of each."""
    def r(v):
        return round(v, 6) if isinstance(v, (int, float)) else v
    return sorted((str(b.get("name")), r(b.get("volume_mm3")),
                   json.dumps([[r(c) for c in q] for q in b.get("bbox_mm") or []]),
                   b.get("faces")) for b in bodies or [])


def _failed_no_op(step, ctx):
    """Crosslink 17 Dec (schema 28 `health`): a step Fusion itself marks as failed (a red step)
    that left its bodies exactly as they were before it (a fillet whose edges were lost rounds
    nothing) is that: nothing. So is one whose health says it is suppressed though the step's
    own flag read otherwise (three such steps on the first schema 28 read; a sketch is drawn
    all the same, a later step may take it). Health "rolled_back" (a step after the design's
    marker) says nothing about the step and is not taken. It is carried as a stated no-op, and
    checked: the rebuild's bodies must match Fusion's after the step, as after any step. -> the
    step's detail
    (`carried`, with its check as `lockstep`), or None where any of that does not hold; the
    step is then translated as before. A timeline read before schema 28 has no health."""
    health = step.get("health")
    if health not in ("error", "suppressed") or not ctx.get("cli") or step.get("entity") == "Sketch":
        return None
    after, before, built = step.get("bodies_after"), ctx.get("fusion_bodies"), ctx.get("built")
    if not isinstance(after, list) or before is None or built is None:
        return None
    fb = _without_lost([b for b in after if b.get("solid") is not False])
    if _body_state(fb) != _body_state(before):
        return None
    names, ok, _groups = match_bodies(fb, built)
    if not ok:
        return None
    msg = step.get("health_message") or "no message"
    why = ("Fusion's own feature failed: {}; it changed nothing".format(msg) if health == "error"
           else "Fusion's health of the step says it is suppressed; it changed nothing")
    out = {"carried": True, "fusion_health": health, "reason": why,
           "lockstep": {"fusion_bodies": len(fb), "built_bodies": len(built),
                        "matched": names.matched, "ok": True}}
    if health == "error":
        out["fusion_failed"] = msg
    return out


# Most of a handler's ways tried for a step switched off in Fusion (each costs two builds).
SWITCH_OFF_WAYS = 3


def _switched_off(step, pos, places, cmds, ctx, cli):
    """Crosslink 20 Dec (owner's decision): a step switched off (suppressed) in Fusion's timeline
    is written into the rebuild all the same and switched off there too (`timeline.suppress`),
    so the rebuild's history reads as Fusion's: the step is there, off, and can be switched on.
    Until now it was left out ("skipped"), and a design with one such step stayed
    partial-but-matching however well the rest matched.

    The step is written by its own handler on the model as it stands before it, and that must
    build: every feature it makes computed without an error. A warning of the engine is kept
    and reported (`on_state_warning`; a text cut whose sketch lies on the body's face and that
    points away from it "removes no material"); a pattern of a feature that is itself switched
    off builds "nothing to copy" and is built once more with the switched-off steps before it
    switched on, which is reported instead where it builds clean. Then the features it made are
    switched off, and the model must match Fusion's bodies after the step, as after any step
    (they are Fusion's bodies before it: a switched-off step changes nothing). What the step
    makes when it is switched on is NOT checked against Fusion: Fusion never computed it, its
    timeline has no faces and no bodies of it (`x.faces` is empty for every switched-off step).
    -> the step's record fields (status translated, `switched_off`), with cmds holding the step
    and its switch-off; or None, with cmds and ctx as they were: the step is skipped as before
    (the reason in ctx["switch_off_failed"])."""
    import copy
    kind = step.get("entity") or "unknown"
    handler = HANDLERS.get(kind)
    fb = step.get("bodies_after")
    st0 = step.get("state_step") or {}
    why = None
    if not cli:
        why = "no SolidCraft to check it"
    elif handler is None:
        why = "no mapping for {} yet".format(kind)
    elif kind == "Sketch":
        # a sketch switched off is no shape; a later feature must not reach for it
        why = "a sketch"
    elif not isinstance(fb, list):
        why = "no bodies recorded after the step"
    elif st0.get("covered_by") is not None or st0.get("mesh_base"):
        why = "in a mesh base"
    if why:
        ctx["switch_off_failed"] = why
        return None
    saved = {k: (copy.copy(v) if isinstance(v, (dict, list, set)) else v) for k, v in ctx.items()}
    mark = len(cmds)

    def undo(reason):
        del cmds[mark:]
        ctx.clear()
        ctx.update(saved)
        ctx["switch_off_failed"] = reason
        return None

    ways, detail = [], {}
    try:
        ctx["out"] = cmds
        place = places.get(pos) if kind in PLACED_KINDS else None
        wstep = placed_step(step, place[0]) if place else None
        if wstep is not None:
            try:
                detail = _placed_emit(handler, wstep, cmds, ctx) or {}
                ways.append(list(cmds[mark:]))
            except Skip:
                pass
            del cmds[mark:]
        if not ways:
            detail = handler(step, cmds, ctx) or {}
            ways.append(list(cmds[mark:]))
        else:
            try:
                handler(step, cmds, ctx)
                ways.append(list(cmds[mark:]))
            except Skip:
                pass
        del cmds[mark:]
    except Skip as e:
        return undo("the step cannot be written: {}".format(e))
    except Exception as e:
        return undo("{}: {}".format(type(e).__name__, e))
    if detail.get("carried"):
        return undo("nothing to switch off")
    for w in detail.get("fallbacks") or ([detail["fallback"]] if detail.get("fallback") else []):
        if w not in ways:
            ways.append(list(w))
    ways = [w for w in ways if w][:SWITCH_OFF_WAYS]
    fusion = _without_lost([b for b in fb if b.get("solid") is not False])
    seen = ctx.get("sc_tl_len", 0)
    earlier = ctx.get("switched_off_cmds") or []
    tid = threading.get_ident()
    last = "no way to write the step"
    for k, way in enumerate(ways):
        made, on_with, warned = None, None, None
        for on_cmds, tag in ((cmds + way, None),
                             ([c for c in cmds if not any(c is s for s in earlier)] + way,
                              "the switched-off steps before it switched on")):
            if tag and not earlier:
                break
            _b, err = lockstep(cli, on_cmds)
            if err:
                if tag is None:
                    last = "does not build: {}".format(err[:200])
                break      # switched on, the step is refused: no use switching others on
            tl = lockstep_timeline.get(tid) or []
            mine = [t for t in tl[seen:] if t.get("type") != "Sketch"] if tag is None else \
                [t for t in tl if t.get("name") in {m.get("name") for m in made or []}]
            if tag is None:
                made = mine
            if not made:
                last = "made no feature to switch off"
                break
            bad = [t for t in mine if t.get("error") or t.get("warning")]
            if any(t.get("error") for t in bad):
                if tag is None:
                    last = "does not build: {}".format(str(bad[0].get("error"))[:200])
                break
            if not bad:
                on_with, warned = tag or "as it stands", None
                break
            # built, with the engine's warning (a cut that removes nothing, a pattern of a
            # feature switched off): kept and reported, unless the step builds without one
            # with the switched-off steps before it switched on
            if tag is None:
                on_with, warned = "as it stands", str(bad[0].get("warning"))[:200]
        if on_with is None:
            continue
        names_off = [t.get("name") for t in made]
        tl_names = [t.get("name") for t in lockstep_timeline.get(tid) or []]
        if not all(names_off) or any(tl_names.count(n) != 1 for n in names_off):
            last = "its features have no names of their own"
            continue
        off = {"command": "timeline.suppress", "params": {"features": names_off, "suppressed": True}}
        built, err = lockstep(cli, cmds + way + [off])
        if err:
            last = "cannot be switched off: {}".format(err[:200])
            continue
        tl = lockstep_timeline.get(tid) or []
        if not all(t.get("suppressed") for t in tl if t.get("name") in names_off):
            last = "stays on after timeline.suppress"
            continue
        names, ok, groups = match_bodies(fusion, built)
        if not ok:
            last = "switched off, the bodies differ from Fusion's: {}".format(
                json.dumps(explain_mismatch(fusion, built, names, groups))[:200])
            continue
        cmds.extend(way)
        cmds.append(off)
        ctx["switched_off_cmds"] = list(earlier) + [off]
        ctx["built"], ctx["names"], ctx["groups"] = built, names, groups
        ctx["sc_tl_len"] = len(tl)
        _note_features(step, names_off, ctx)
        ctx.pop("switch_off_failed", None)
        rec = {k2: v for k2, v in detail.items()
               if k2 not in ("fallback", "fallbacks", "strict_ways", "kernel_ways", "faces_ways")}
        rec.update(status="translated", commands=len(way) + 1, switched_off=True,
                   on_state_checked=False, switched_off_features=len(names_off),
                   lockstep={"fusion_bodies": len(fusion), "built_bodies": len(built),
                             "matched": names.matched, "ok": True})
        if on_with != "as it stands":
            rec["built_on_with"] = on_with
        if warned:
            rec["on_state_warning"] = warned
        if k:
            rec["fallbacks_used"] = k
        return rec
    return undo(last)


# Fit points per curved piece of a letter outline. 17 instead of 9 changed no letter's volume
# on a business card design and made the build several times slower.
TEXT_SPLINE_POINTS = 9

# Two bodies count as the same when their volumes differ by no more than 0.2 %, or by this
# much for very small bodies: a 2 mm3 letter is 0.5 % off at a 0.01 mm3 difference.
BODY_VOLUME_FLOOR_MM3 = 0.02


def _profile_text(prof, texts):
    """The sketch's text record a text profile names, or None.

    Crosslink 16 Dec: by its token first. Fusion's entity tokens are not stable (its API
    reference: compare the entities, never the tokens), and four text extrudes named a token
    their sketch's text list did not hold. Then by its place in the list (`text_index`, schema
    28), and last by its words where exactly one text of the sketch has them (and the extent,
    where both carry one, agrees)."""
    got = next((t for t in texts if t.get("token") and t.get("token") == prof.get("text_token")), None)
    if got:
        return got
    k = prof.get("text_index")
    if isinstance(k, int):
        got = next((t for t in texts if t.get("index") == k), None)
        if got and got.get("text") == prof.get("text"):
            return got
    same = [t for t in texts if prof.get("text") and t.get("text") == prof.get("text")]
    if len(same) != 1:
        return None
    a, b = prof.get("bbox_mm"), same[0].get("bbox_mm")
    if a and b and any(abs(a[i][j] - b[i][j]) > 1e-3 for i in range(2) for j in range(3)):
        return None
    return same[0]


def text_outline(prof, step, ctx, out):
    """Draw a sketch text as the outline curves Fusion made of it, in a sketch of its own.

    The words and the font are in the timeline too, but an outline is the same shape on any
    machine with any fonts. The text is then geometry, not editable text.
    """
    sk = (ctx.get("sketch_recs") or {}).get(prof.get("sketch")) or {}
    text = _profile_text(prof, sk.get("texts") or [])
    spec = (ctx.get("plane_specs") or {}).get(prof.get("sketch"))
    if not text or not spec or not text.get("outline"):
        raise Skip("sketch text has no recorded outline")
    if text.get("outline_count", 0) > len(text["outline"]):
        raise Skip("sketch text outline is larger than what was recorded")
    out.append({"command": "sketch.create", "params": {"plane": spec}})
    ctx["use_sketch"] = "Sketch{}".format(sum(1 for c in out if c["command"] == "sketch.create"))
    for c in text["outline"]:
        t = c.get("type")
        if t == "Line3D":
            if math.hypot(c["start"][0] - c["end"][0], c["start"][1] - c["end"][1]) < 1e-7:
                continue
            out.append({"command": "sketch.line", "params": {"points": [c["start"][:2], c["end"][:2]]}})
        elif t == "Arc3D":
            a, b = (c["start"], c["end"]) if (c.get("normal") or [0, 0, 1])[2] >= 0 else (c["end"], c["start"])
            out.append({"command": "sketch.arc.center_point", "params": {
                "center": c["center"][:2], "start": a[:2], "end": b[:2]}})
        elif t == "Circle3D":
            out.append({"command": "sketch.circle.center", "params": {
                "center": c["center"][:2], "radius": c["radius_mm"]}})
        elif c.get("samples"):
            pts = [q[:2] for q in c["samples"]]
            if len(pts) > TEXT_SPLINE_POINTS:
                stp = (len(pts) - 1) / (TEXT_SPLINE_POINTS - 1.0)
                pts = [pts[int(round(k * stp))] for k in range(TEXT_SPLINE_POINTS)]
            out.append({"command": "sketch.spline.fit_point", "params": {"points": pts}})
        else:
            raise Skip("sketch text outline holds a {} that is not drawn yet".format(t))


lockstep_timeline = {}   # thread id -> SolidCraft's timeline of the last successful build
lockstep_snaps = {}      # thread id -> the last builds: [(commands, bodies as measured, features per body)]
lockstep_stats = {}      # thread id -> {"full": n, "fast": n, "measured": bodies measured on the fast path}
LOCKSTEP_FAST_BODIES = 150   # from this many bodies on, a check measures only what changed
LOCKSTEP_SNAPS = 4



class BuildCache(object):
    """Results of builds, kept across runs: a check whose script (and every file it imports, and
    the engine) is the same as one already built gets that build's result back instead of
    building it again. A run after a translator change then builds only from the first command
    the change touched, in the designs it touched. Errors that are not the engine's verdict on
    the script (a timeout, a session that ended) are not kept. Bodies are stored once each, so the
    many checks of a design of thousands of bodies share them."""

    def __init__(self, path):
        import sqlite3
        import zlib
        self.zlib = zlib
        self.lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=120)
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("create table if not exists r (k text primary key, v blob)")
        self.db.execute("create table if not exists b (h text primary key, v blob)")
        self.db.commit()
        self.stamps = {}
        self.hits = self.misses = 0

    def _stamp(self, path):
        try:
            st = os.stat(path)
            return "{}|{}|{}".format(path, st.st_size, st.st_mtime_ns)
        except OSError:
            return path + "|missing"

    def key(self, kind, cli, cmds):
        h = hashlib.sha256()
        h.update(json.dumps([kind, self.stamps.setdefault(cli, self._stamp(cli))]).encode())
        h.update(json.dumps(cmds, sort_keys=True, separators=(",", ":")).encode())
        for c in cmds:
            if (c.get("command") or "").startswith("file.") or c.get("command") == "component.insert_design":
                fp = (c.get("params") or {}).get("path")
                if isinstance(fp, str):
                    h.update(self._stamp(fp).encode())
        return h.hexdigest()

    def get(self, k):
        with self.lock:
            row = self.db.execute("select v from r where k = ?", (k,)).fetchone()
            if row is None:
                self.misses += 1
                return None
            v = json.loads(self.zlib.decompress(row[0]))
            refs = v.pop("_body_refs", None)
            if refs is not None:
                bodies = []
                for h in refs:
                    b = self.db.execute("select v from b where h = ?", (h,)).fetchone()
                    if b is None:
                        self.misses += 1
                        return None
                    bodies.append(json.loads(self.zlib.decompress(b[0])))
                v[v.pop("_body_key")] = bodies
            self.hits += 1
            return v

    def put(self, k, v):
        v = dict(v)
        for bk in ("bodies",):
            if isinstance(v.get(bk), list) and all(isinstance(b, dict) for b in v[bk]):
                refs = []
                with self.lock:
                    for b in v[bk]:
                        raw = json.dumps(b, sort_keys=True, separators=(",", ":")).encode()
                        h = hashlib.sha256(raw).hexdigest()
                        self.db.execute("insert or ignore into b values (?, ?)", (h, self.zlib.compress(raw)))
                        refs.append(h)
                v["_body_refs"], v["_body_key"] = refs, bk
                del v[bk]
        raw = self.zlib.compress(json.dumps(v, separators=(",", ":")).encode())
        with self.lock:
            self.db.execute("insert or replace into r values (?, ?)", (k, raw))
            self.db.commit()


BUILD_CACHE = None    # set in main(): --build-cache, or $CROSSLINK_BUILD_CACHE
STEP_READER = None    # set in main(): --step-reader, or $CROSSLINK_STEP_READER


def _with_reader(cmds, reader):
    """These commands with every STEP import read by `reader` (None: the engine's default).
    SolidCraft 0.62 to 0.66 read a large STEP file many times slower with their default reader
    than 0.59 did (6 MB: 88 s on 0.59, over 5 minutes on 0.66, 6 s with cadmpeg), but cadmpeg
    reads a few files as open shells: every import it makes is checked, and read again by the
    default reader when it does not give what Fusion had."""
    out = []
    for c in cmds:
        if c.get("command") == "file.insert_step":
            p = {k: v for k, v in (c.get("params") or {}).items() if k != "reader"}
            if reader:
                p["reader"] = reader
            c = dict(c, params=p)
        out.append(c)
    return out


def _engine_verdict(err):
    """True when an error is the engine's answer to the script itself (worth keeping)."""
    return err is None or (isinstance(err, str) and err.startswith("error: step"))


def cli_error(text):
    """What the CLI printed when it refused a script, from its error on. -> lines, at least one

    SolidCraft 0.77 prints the warnings of the imports first (`<file>: step 81: warning: ...`, up to
    hundreds of lines) and the error after them, so the first line is not the reason. The reason
    is more than a text for the report: its `error: step N (command)` decides whether an answer is
    kept in the build cache and which command another way is tried for."""
    lines = (text or "").strip().splitlines()
    at = next((i for i, ln in enumerate(lines) if ln.startswith("error:")), None)
    if at is None:
        at = next((i for i, ln in enumerate(lines)
                   if ln.strip() and not re.search(r"(^|: )warning: ", ln)), 0)
    return lines[at:] or ["no output"]


def _cli_json(cli, args, cmds):
    """Run the CLI on a script. -> (parsed JSON, None) or (None, error)"""
    if BUILD_CACHE is None:
        return _cli_json_run(cli, args, cmds)
    k = BUILD_CACHE.key(["cli"] + list(args), cli, cmds)
    got = BUILD_CACHE.get(k)
    if got is not None:
        return got.get("res"), got.get("err")
    res, err = _cli_json_run(cli, args, cmds)
    if _engine_verdict(err) and (err is not None or res is not None):
        BUILD_CACHE.put(k, {"res": res, "err": err})
    return res, err


def _cli_json_run(cli, args, cmds):
    """Run the CLI on a script. -> (parsed JSON, None) or (None, error)"""
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds}, fh)
        p = cli_run([cli, args[0], tmp] + list(args[1:]), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=LOCKSTEP_TIMEOUT_S, cwd=os.path.dirname(cli) or None)
        txt = (p.stdout or "").strip()
        if not txt[:1] in ("{", "["):
            return None, cli_error(p.stderr or p.stdout)[0][:300]
        return json.loads(txt), None
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except Exception as e:
        return None, "{}: {}".format(type(e).__name__, e)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _snap(cmds, bodies, feats):
    snaps = lockstep_snaps.setdefault(threading.get_ident(), [])
    snaps.append((list(cmds), bodies, feats))
    del snaps[:-LOCKSTEP_SNAPS]


def _lockstep_fast(cli, cmds, snap):
    """Crosslink 2026-11-16: the check for a big assembly.

    Measuring is what a check costs: SolidCraft's eval takes the mass properties of every body,
    47 s on all cores for the 2,400 bodies of a motherboard, at every step (one assembly: 85 min
    for 55 steps). A step changes a handful of them. So from LOCKSTEP_FAST_BODIES bodies on, the
    script is run with two read-only commands at its end (the body names, and for each body the
    features that made or changed it), the engine's own word on what each new command created
    or changed is taken from its results, and only those bodies are measured in a second run.
    Every other body keeps the measurement of the last build this script is a continuation of.
    -> (bodies, None), (None, error), or None when the full check has to do it
    """
    old_cmds, old_bodies, old_feats = snap
    n = len(old_cmds)
    if any(c.get("command", "").startswith("component.") for c in cmds[n:]):
        return None          # a body in another component: names and places may differ
    res, err = _cli_json(cli, ["run", "--results"], cmds + [
        {"command": "document.inspect", "params": {"bodies": "names"}},
        {"command": "model.body_features", "params": {}}])
    if err:
        return None, err
    if not isinstance(res, list) or len(res) != len(cmds) + 2:
        return None
    doc, bf = res[-2] or {}, res[-1] or {}
    names = doc.get("bodies")
    if not isinstance(names, list) or len(set(names)) != len(names):
        return None
    feats = {b.get("body"): [f.get("id") for f in b.get("features") or []] for b in bf.get("bodies") or []}
    have = {b.get("name"): b for b in old_bodies}
    need = set()
    for r in res[n:len(cmds)]:
        if isinstance(r, dict):
            need.update(r.get("created_bodies") or [])
            need.update(r.get("changed_bodies") or [])
    for nm in names:
        if nm not in have or (old_feats is not None and feats.get(nm) != old_feats.get(nm)):
            need.add(nm)
    need = [nm for nm in names if nm in need]
    if len(need) * 2 > len(names):
        return None
    got = {}
    if need:
        res2, err2 = _cli_json(cli, ["run", "--results"], cmds + [
            {"command": "inspect.measure", "params": {"bodies": need}}])
        if err2 or not isinstance(res2, list) or not res2:
            return None
        got = {b.get("name"): b for b in (res2[-1] or {}).get("bodies") or []}
        if any(nm not in got for nm in need):
            return None
    bodies = [got.get(nm) or have[nm] for nm in names]
    lockstep_timeline[threading.get_ident()] = doc.get("timeline") or []
    _snap(cmds, bodies, feats)
    st = lockstep_stats.setdefault(threading.get_ident(), {})
    st["fast"] = st.get("fast", 0) + 1
    st["measured"] = st.get("measured", 0) + len(need)
    return [b for b in bodies if b.get("measured_by") != "mesh"], None


USE_SESSION = os.environ.get("CROSSLINK_SESSION", "1") != "0"
lockstep_sessions = {}   # thread id -> Session
READ_ONLY = ("sketch.inspect", "document.", "inspect.", "model.")
QUIET_COMMANDS = ("sketch.", "parameters.add", "component.create")   # change no body by themselves


class Session(object):
    """Crosslink 2026-11-16 (evening): one open SolidCraft design per translation thread.

    `solidcraft-cli eval` builds the whole script from nothing at every check and measures every
    body: 47 s for an assembly of 2,400 bodies, 35 s even when only the changed bodies are
    measured, at each of 55 steps. SolidCraft's headless session (`solidcraft-cli mcp
    --headless`) keeps the design open instead: a check applies only the commands that are new,
    takes back with undo the ones the script no longer has, and measures the bodies the engine
    says those commands created or changed. A step then costs milliseconds.

    What is kept: the commands applied, the design's fingerprint after each (timeline, body and
    sketch names), how many undo steps each took, and the last measurement of every body. If
    undo does not lead back to the recorded fingerprint, the session starts a new design and
    applies the script again. The finished script is still built from nothing by `run --save`
    and measured in full by `verify`, so the session only speeds up the steps in between.
    """

    def __init__(self, cli):
        self.cli = cli
        self.proc = subprocess.Popen([cli, "mcp", "--headless", "--allow-any-path"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     cwd=os.path.dirname(cli) or None)
        self.buf, self.rid = b"", 0
        self.builds, self.mem_checked = 0, time.time()
        self.memory_peak, self.memory_killed = 0, None
        if SESSION_MAX_BYTES:
            threading.Thread(target=self._watch_memory, daemon=True).start()
        # Windows' select() takes sockets only: on a pipe it fails with "OSError: [WinError 10093]
        # Either the application has not called WSAStartup", so every check fell back to `eval`.
        # There a thread reads the pipe into a queue and rpc() waits on the queue instead.
        self.chunks = None
        if os.name == "nt":
            import queue
            self.chunks = queue.Queue()
            threading.Thread(target=self._pump, daemon=True).start()
        self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                "clientInfo": {"name": "crosslink-translator", "version": "1"}})
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode() + b"\n")
        self.proc.stdin.flush()
        self.fresh()

    def fresh(self):
        self.applied, self.undos, self.touched, self.secs = [], [], [], []
        self.cache, self.stale, self.all_stale = {}, set(), False
        self.fps = [None]
        self.fps[0] = self.fingerprint()[0]

    def close(self):
        try:
            kill_tree(self.proc)   # on Windows the session itself is a child of the CLI
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            pass

    def _watch_memory(self):
        """The limit between checks (_session_too_big) cannot stop a session that grows within one
        check or before it has done SESSION_MIN_BUILDS of them: on one design a session went from
        nothing to 38 GB in 45 minutes. So while it runs, its memory is looked at here too, and past
        twice the limit it is ended. The check waiting on it then fails, and the steps fall back to
        `eval`, a new process per check."""
        while self.proc.poll() is None:
            time.sleep(SESSION_MEM_EVERY_S / 2)
            used = tree_memory(self.proc.pid)
            if not used or self.proc.poll() is not None:
                continue
            self.memory_peak = max(self.memory_peak, used)
            if SESSION_MAX_BYTES and used > 2 * SESSION_MAX_BYTES:
                self.memory_killed = used
                kill_tree(self.proc)
                return

    def _pump(self):
        """Windows only: move the session's output into self.chunks; b"" when it ends."""
        fd = self.proc.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 1 << 20)
            except OSError:
                chunk = b""
            self.chunks.put(chunk)
            if not chunk:
                return

    def _read(self, fd, left):
        """The next output of the session, waiting at most `left` seconds. -> bytes (b"" at its end)"""
        if self.chunks is not None:
            import queue
            try:
                return self.chunks.get(timeout=left)
            except queue.Empty:
                raise TimeoutError("timeout")
        import select
        if not select.select([fd], [], [], left)[0]:
            raise TimeoutError("timeout")
        return os.read(fd, 1 << 20)

    def rpc(self, method, params, timeout=None):
        import time
        timeout = timeout or LOCKSTEP_TIMEOUT_S   # read at call time: --verify-timeout changes it
        self.rid += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.rid, "method": method,
                                          "params": params}).encode("utf-8") + b"\n")
        self.proc.stdin.flush()
        end, fd = time.time() + timeout, self.proc.stdout.fileno()
        while True:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                if not line.strip():
                    continue
                msg = json.loads(line.decode("utf-8"))
                if msg.get("id") == self.rid:
                    return msg
            left = end - time.time()
            if left <= 0:
                raise TimeoutError("timeout")
            chunk = self._read(fd, left)
            if not chunk:
                raise RuntimeError("the SolidCraft session ended")
            self.buf += chunk

    def call(self, tool, args):
        """-> (result, None) or (None, the engine's error text)"""
        msg = self.rpc("tools/call", {"name": tool, "arguments": args})
        if "error" in msg:
            return None, str((msg["error"] or {}).get("message"))
        res = msg.get("result") or {}
        text = "".join(c.get("text") or "" for c in res.get("content") or [])
        if res.get("isError"):
            return None, text
        try:
            return json.loads(text), None
        except ValueError:
            return {"text": text}, None

    def ex(self, command, params=None):
        return self.call("execute", {"command": command, "params": params or {}})

    def fingerprint(self):
        doc, err = self.ex("document.inspect", {"bodies": "names", "timeline": "summary"})
        if err:
            raise RuntimeError("document.inspect: " + err)
        fp = (tuple((t.get("id"), t.get("name")) for t in doc.get("timeline") or []),
              tuple(doc.get("bodies") or []),
              tuple(sk.get("name") if isinstance(sk, dict) else sk for sk in doc.get("sketches") or []),
              doc.get("active_sketch") if not isinstance(doc.get("active_sketch"), dict)
              else doc["active_sketch"].get("name"), len(doc.get("params") or []))
        return fp, doc.get("undo") or 0

    def touch(self, i):
        t = self.touched[i]
        if t is None:
            self.all_stale = True
        else:
            self.stale |= t

    def back_to(self, k, or_again=False):
        """Undo down to the first k commands. -> True, or False when undo did not get there

        or_again: the caller applies the commands to a new design when this is False. Then undo
        is given up where it would take longer than that (2 Jan: in a design of 2,400 bodies
        each undo took 40 s after a heavy command; 500 of them would have taken 6 hours,
        applying the commands again took 2 minutes)."""
        steps, again, took = 0, sum(self.secs[:k]), []
        for i in range(len(self.applied) - 1, k - 1, -1):
            if self.undos[i] is None:
                return False
            steps += self.undos[i]
            self.touch(i)
        for left in range(steps, 0, -1):
            if or_again and len(took) >= 3 and left * sum(took[-3:]) / 3.0 > again + 10.0:
                return False
            t0 = time.time()
            _r, err = self.call("undo", {})
            if err:
                return False
            took.append(time.time() - t0)
        if self.fingerprint()[0] != self.fps[k]:
            return False
        del self.applied[k:], self.undos[k:], self.touched[k:], self.secs[k:], self.fps[k + 1:]
        return True

    def apply(self, c):
        """One more command. -> None or the error, worded as the CLI words a script's"""
        name, t0 = c.get("command") or "", time.time()
        before = self.fingerprint()
        res, err = self.ex(name, c.get("params") or {})
        self.reply = res
        if err:
            if self.fingerprint()[0] != before[0]:
                raise RuntimeError("a refused command left something behind")
            return "error: step {} ({}): {}".format(len(self.applied) + 1, name, err)
        after = self.fingerprint()
        if name.startswith(READ_ONLY):
            n, t = 0, set()
        else:
            n = after[1] - before[1]
            if n < 1:
                # the undo history is full (it holds 200 steps) or the count did not move
                n = 1 if after[1] >= 200 else (0 if after[0] == before[0] else None)
            res = res if isinstance(res, dict) else {}
            if name == "body.rename":
                t = {(c.get("params") or {}).get("body"), (c.get("params") or {}).get("name")}
            elif any(k in res for k in ("created_bodies", "changed_bodies", "removed_bodies")):
                t = set(res.get("created_bodies") or []) | set(res.get("changed_bodies") or []) \
                    | set(res.get("removed_bodies") or [])
            elif name.startswith(QUIET_COMMANDS):
                t = set()
            else:
                t = None          # not known what it changed: measure everything
        self.applied.append(c)
        self.undos.append(n)
        self.touched.append(t)
        self.secs.append(time.time() - t0)
        self.fps.append(after[0])
        self.touch(len(self.applied) - 1)
        return None

    def build(self, cmds):
        """Bring the open design to this script and measure. -> (bodies, timeline, None) or (None, None, error)"""
        k = 0
        while k < len(self.applied) and k < len(cmds) and self.applied[k] == cmds[k]:
            k += 1
        if k < len(self.applied) and not self.back_to(k, or_again=True):
            _r, err = self.call("new_design", {})
            if err:
                raise RuntimeError("new_design: " + err)
            self.fresh()
        for c in cmds[len(self.applied):]:
            err = self.apply(c)
            if err:
                return None, None, err
        got, err = self.ex("inspect.measure", {"names_only": True})
        if err:
            raise RuntimeError("inspect.measure: " + err)
        world = got.get("bodies") or []
        names = [b.get("name") for b in world]
        if len(set(names)) != len(names):
            raise RuntimeError("two bodies of one name")
        if self.all_stale:
            self.cache = {}
        need = [b["name"] for b in world if b["name"] not in self.cache or b["name"] in self.stale
                or b.get("definition") in self.stale]
        for i in range(0, len(need), 400):
            got, err = self.ex("inspect.measure", {"bodies": need[i:i + 400]})
            if err:
                raise RuntimeError("inspect.measure: " + err)
            for b in got.get("bodies") or []:
                self.cache[b.get("name")] = b
        if any(nm not in self.cache for nm in names):
            raise RuntimeError("a body was not measured")
        self.cache = {nm: self.cache[nm] for nm in names}
        self.stale, self.all_stale = set(), False
        doc, err = self.ex("document.inspect", {"bodies": False})
        if err:
            raise RuntimeError("document.inspect: " + err)
        st = lockstep_stats.setdefault(threading.get_ident(), {})
        st["session"] = st.get("session", 0) + 1
        st["measured"] = st.get("measured", 0) + len(need)
        return [self.cache[nm] for nm in names], doc.get("timeline") or [], None


def end_session():
    s = lockstep_sessions.pop(threading.get_ident(), None)
    if s:
        s.close()


SESSION_MAX_BYTES = None     # set in main(): --session-max-gb, or a share of the machine's memory
SESSION_MEM_EVERY_S = 60     # how often a session's memory is looked at
SESSION_MIN_BUILDS = 20      # checks a session gets after a start before it may be restarted


def physical_memory():
    """-> bytes of RAM, or None"""
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
                           [(n, ctypes.c_ulonglong) for n in ("total", "avail", "page_total", "page_avail",
                                                              "virt_total", "virt_avail", "ext_avail")]
            m = MemoryStatus()
            m.dwLength = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.total
            return None
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except Exception:
        return None


def tree_memory(pid):
    """-> bytes held by a process and its children (Windows: private bytes, which also counts
    what was paged out; elsewhere resident size), or None"""
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process -Filter \"ProcessId={0} or ParentProcessId={0}\" "
                 "| ForEach-Object {{ $_.PrivatePageCount }}".format(int(pid))],
                capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL).stdout
            return sum(int(x) for x in out.split() if x.isdigit())
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True,
                             timeout=30).stdout
        total = 0
        for line in out.splitlines():
            p = line.split()
            if len(p) == 3 and str(pid) in (p[0], p[1]):
                total += int(p[2]) * 1024
        return total
    except Exception:
        return None


def _session_too_big(s, st):
    """A session keeps everything it was asked to do (undo history): on a large assembly it
    grew past 39 GB on a 64 GB machine before the system began to kill processes. Past the
    limit it is ended; the next check starts a fresh one, which costs one replay of the script
    and changes no result."""
    if not SESSION_MAX_BYTES or s.builds < SESSION_MIN_BUILDS or \
            time.time() - s.mem_checked < SESSION_MEM_EVERY_S:
        return False
    s.mem_checked = time.time()
    used = tree_memory(s.proc.pid)
    if not used:
        return False
    st["session_memory_peak_gb"] = round(max(st.get("session_memory_peak_gb", 0), used / 2 ** 30), 2)
    if used <= SESSION_MAX_BYTES:
        return False
    st["session_memory_restarts"] = st.get("session_memory_restarts", 0) + 1
    return True


def _lockstep_session(cli, cmds):
    """-> (bodies, None), (None, error), or None when the session could not do it"""
    tid = threading.get_ident()
    try:
        s = lockstep_sessions.get(tid)
        if s is not None and _session_too_big(s, lockstep_stats.setdefault(tid, {})):
            end_session()
            s = None
        if s is None:
            s = lockstep_sessions[tid] = Session(cli)
        s.builds += 1
        bodies, tl, err = s.build(cmds)
        if s.memory_peak:
            st = lockstep_stats.setdefault(tid, {})
            st["session_memory_peak_gb"] = round(max(st.get("session_memory_peak_gb", 0), s.memory_peak / 2 ** 30), 2)
        if err:
            return None, err.splitlines()[0][:300] if err.strip() else "no output"
        lockstep_timeline[tid] = tl
        return [b for b in bodies if b.get("measured_by") != "mesh"], None
    except Exception as e:
        s = lockstep_sessions.get(tid)
        end_session()
        st = lockstep_stats.setdefault(tid, {})
        if s is not None and s.memory_killed:
            st["session_memory_kills"] = st.get("session_memory_kills", 0) + 1
        st["session_failed"] = st.get("session_failed", 0) + 1
        st["session_error"] = "{}: {}".format(type(e).__name__, e)[:200]
        return None


# 30 Dec: thread id -> number of commands from which on every check builds the script from nothing.
# SolidCraft 0.77 moved a face of one body only when the body had been measured just before, as the
# open session does at every check; `eval` and `run` refuse the same script ("two of its edges
# would lie on each other"). Every step matched, and the design came out without a rebuild. See one().
clean_from = {}


def lockstep(cli, cmds):
    """Build the script so far. -> (bodies, None) or (None, error)"""
    if BUILD_CACHE is None:
        return _lockstep_build(cli, cmds)
    tid = threading.get_ident()
    k = BUILD_CACHE.key("lockstep-clean" if _build_clean(cmds) else "lockstep", cli, cmds)
    got = BUILD_CACHE.get(k)
    if got is not None:
        lockstep_timeline[tid] = got.get("timeline") or []
        st = lockstep_stats.setdefault(tid, {})
        st["cached"] = st.get("cached", 0) + 1
        return got.get("bodies"), got.get("err")
    bodies, err = _lockstep_build(cli, cmds)
    if _engine_verdict(err):
        BUILD_CACHE.put(k, {"bodies": bodies, "err": err, "timeline": lockstep_timeline.get(tid) or []})
    return bodies, err


def _build_clean(cmds):
    n = clean_from.get(threading.get_ident())
    return n is not None and len(cmds) >= n


def _lockstep_build(cli, cmds):
    if USE_SESSION and not _build_clean(cmds):
        got = _lockstep_session(cli, cmds)
        if got is not None:
            return got
    snaps = lockstep_snaps.get(threading.get_ident()) or []
    snap = next((s for s in reversed(snaps) if len(s[0]) <= len(cmds) and cmds[:len(s[0])] == s[0]), None)
    if snap and len(snap[1]) >= LOCKSTEP_FAST_BODIES:
        fast = _lockstep_fast(cli, cmds, snap)
        if fast is not None:
            return fast
    res, err = _cli_json(cli, ["eval"], cmds)
    if err:
        return None, err
    if not isinstance(res, dict):
        return None, "no output"
    lockstep_timeline[threading.get_ident()] = res.get("timeline") or []
    bodies = res.get("bodies") or []
    if len(bodies) >= LOCKSTEP_FAST_BODIES:
        _snap(cmds, bodies, None)
    st = lockstep_stats.setdefault(threading.get_ident(), {})
    st["full"] = st.get("full", 0) + 1
    # An inserted mesh is listed among the bodies; Fusion's body lists hold solids only.
    return [b for b in bodies if b.get("measured_by") != "mesh"], None


def _sig(b):
    return (b.get("faces"), round(b.get("volume_mm3") or 0.0, 4), round(b.get("area_mm2") or 0.0, 4),
            tuple(round(v, 5) for c in (b.get("bbox_mm") or []) for v in c))


# 3 Dec: a body SolidCraft refuses to import from Fusion's state file. In one assembly Fusion's
# STEP export of a thin contact strip had a shell that is not closed (68 edges each used by four
# faces); SolidCraft left it out ("solid 'Body1': not imported: ... edge loop ... is not
# connected"), 2,399 of 2,400 bodies came in, and since no state could pair up after that, every
# later frozen state was refused too. Such a body is now written down when its state is taken
# and left out of every later comparison: the rest of Fusion's state is still used.
# Thread id -> [(Fusion body name, _sig)] of the bodies lost that way.
import_lost = {}
_IMPORT_LOSS = re.compile(r"^solid '(.*)': (?:not imported|left out):")


def _import_losses(cli, cmds):
    """Names of the solids SolidCraft leaves out when it inserts these files. -> set or None"""
    res, err = _cli_json(cli, ["run", "--results", "--allow-errors"], cmds)
    if err or not isinstance(res, list):
        return None
    lost = set()
    for r in res:
        if not isinstance(r, dict):
            continue
        for w in r.get("warnings") or []:
            m = _IMPORT_LOSS.match(w if isinstance(w, str) else "")
            if m:
                lost.add(m.group(1))
    return lost


def _without_lost(bodies):
    """Fusion's bodies less those SolidCraft could not import earlier (one per entry)."""
    lost = list(import_lost.get(threading.get_ident()) or [])
    if not lost or not isinstance(bodies, list):
        return bodies
    out = []
    for b in bodies:
        key = (b.get("name"), _sig(b))
        if key in lost:
            lost.remove(key)
        else:
            out.append(b)
    return out


def use_frozen_state(step, cmds, mark, ctx, cli, rec):
    """Crosslink 2026-11-15 (evening, schema 22): take a step's result from Fusion.

    Where a step could not be translated, did not build, or built something else, and the
    extractor wrote the bodies that step made or changed as a STEP file, those bodies replace
    their counterparts in the rebuild: the old ones are removed, the file is inserted, and the
    script carries on from Fusion's own state. The step is then geometry without a recipe
    ("frozen"); the steps before and after it stay editable. -> True if the state was taken
    """
    st = step.get("state_step") or {}
    after = step.get("bodies_after")
    if st.get("frozen") and st.get("unchanged") and isinstance(after, list) and ctx.get("built") is not None \
            and rec.get("status") in ("untranslated", "build-failed", "error"):
        # Fusion says the step changed no solid body (a sketch, a position, a face moved by
        # nothing): there is no state to take over. If the rebuild still pairs with Fusion's
        # bodies, the step is left out and counted with the frozen ones.
        solid = _without_lost([b for b in after if b.get("solid") is not False])
        names0, ok0, groups0 = match_bodies(solid, ctx["built"])
        if ok0:
            rec.update(status="frozen", frozen_because=rec.pop("reason", None), frozen_file=None,
                       left_out="changes no solid body")
            return True
        # Fusion's "unchanged" means no body was made or changed; a step can still take bodies
        # away (a Delete Face of a body's every face). Every body Fusion has after it has its
        # partner, and the rebuild's bodies left over are the partners of bodies Fusion had
        # before the step and has no more: the step's result is the rebuild without them.
        used = {n for pr in names0.pairs or [] if pr for n in pr}
        left = [b.get("name") for b in ctx["built"] if b.get("name") not in used]
        still = {b.get("name") for b in solid}
        names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
        gone = set()
        for b in ctx.get("fusion_bodies") or []:
            if b.get("name") not in still and b.get("name") in names:
                gone.update(groups.get(b["name"]) or [names[b["name"]]])
        if names0.matched != len(solid) or not left or not set(left) <= gone:
            return False
        del cmds[mark:]
        cmds.append({"command": "solid.remove", "params": {"bodies": left}})
        built, err = lockstep(cli, cmds)
        names1, ok1, groups1 = match_bodies(solid, built) if not err else (None, False, None)
        if not ok1:
            del cmds[mark:]
            return False
        rec.update(status="frozen", frozen_because=rec.pop("reason", None), frozen_file=None,
                   left_out="takes bodies away only", bodies_removed=len(left),
                   commands=len(cmds) - mark,
                   lockstep={"fusion_bodies": len(solid), "built_bodies": len(built),
                             "matched": names1.matched, "ok": True})
        ctx["built"], ctx["names"], ctx["groups"] = built, names1, groups1
        ctx["sc_tl_len"] = len(lockstep_timeline.get(threading.get_ident()) or [])
        return True
    if not (st.get("frozen") and st.get("file")) or not isinstance(after, list):
        return False
    path = os.path.join(ctx.get("src_dir") or "", st["file"])
    if not os.path.exists(path):
        return False
    after = _without_lost([b for b in after if b.get("solid") is not False])
    before = ctx.get("fusion_bodies") or []
    names, groups = ctx.get("names") or {}, ctx.get("groups") or {}
    now = {}
    for b in after:
        now.setdefault(b.get("name"), []).append(_sig(b))
    # counterparts of every body the step changed or used up
    old = []
    for b in before:
        if _sig(b) not in now.get(b.get("name"), []) and b.get("name") in names:
            old.extend(groups.get(b["name"]) or [names[b["name"]]])
    # 19 Nov: a step that built but did not match was paired after it was built, so its own new
    # bodies ("Body1 (2)" of a mirror) are among the counterparts. The step is undone below and
    # renaming them failed ("no body"): keep only bodies that stood before the step.
    if ctx.get("built_before") is not None:
        there = {b.get("name") for b in ctx["built_before"]}
        old = [o for o in old if o in there]
    saved = cmds[mark:]
    del cmds[mark:]
    if old:
        # The import that follows may give a new body the very name a removed one had, and a
        # name then means two bodies to every feature that uses it (Hose crank: the final
        # rename brought the removed bodies back). So the bodies leave under a name of their own.
        gone = []
        for n, o in enumerate(sorted(set(old))):
            # 19 Nov: a short name of its own. Bodies from an earlier Fusion state already carry
            # long names, and "<name> (replaced at step 8)" went past SolidCraft's 128 characters
            # (in one assembly the whole step was refused).
            tomb = "replaced at step {} #{}".format(step.get("index"), n)
            cmds.append({"command": "body.rename", "params": {"body": o, "name": tomb}})
            gone.append(tomb)
        cmds.append({"command": "solid.remove", "params": {"bodies": gone}})
    plain = [{"command": "file.insert_step", "params": {"path": one, "name": _import_name(step, k)}}
             for k, one in enumerate(state_files(st, ctx.get("src_dir")))]
    base_len = len(cmds)
    for reader in ([STEP_READER, None] if STEP_READER else [None]):
      del cmds[base_len:]
      inserts = _with_reader(plain, reader)
      cmds.extend(inserts)
      built, err = lockstep(cli, cmds)
      ok, lost_now = False, []
      if not err:
          had = {b.get("name") for b in (ctx.get("built_before") or [])} | \
                {b.get("name") for b in (ctx.get("built") or [])}
          fresh = {b.get("name") for b in built} - had
          names2, ok, groups2 = match_bodies(after, built, fresh)
          if not ok and names2.matched == len(after):
              # every Fusion body has its partner; what is left over are remains of steps that
              # went wrong earlier. Fusion's state is now in the model, so they can go.
              # 19 Nov: by pair, not by Fusion name. A file with a new copy of a component also
              # holds the copies already there, and in an assembly many bodies are called "Body1":
              # by name only one of them counted as used and paired bodies were removed.
              used = {b for pair in (names2.pairs or []) if pair for b in pair}
              left = [b.get("name") for b in built if b.get("name") not in used]
              cmds.append({"command": "solid.remove", "params": {"bodies": left}})
              built2, err2 = lockstep(cli, cmds)
              if err2:
                  cmds.pop()
              else:
                  built = built2
                  names2, ok, groups2 = match_bodies(after, built, fresh)
                  rec["leftovers_removed"] = len(left)
          if not ok:
              # 3 Dec: every rebuilt body has its partner and only Fusion bodies are left without
              # one. If SolidCraft says it left exactly such bodies out of the file, the state is
              # Fusion's less those bodies (see import_lost).
              alone = [b for b, pair in zip(after, names2.pairs or []) if not pair]
              used = {b for pair in (names2.pairs or []) if pair for b in pair}
              spare = [b.get("name") for b in built if b.get("name") not in used]
              if alone and not spare:
                  refused = _import_losses(cli, inserts)
                  # bodies of an expanded linked design are named "Body1 [<component>]"; the STEP
                  # file, and so SolidCraft's warning, names them "Body1"
                  bare = [re.sub(r" \[[^\]]*\]$", "", b.get("name") or "") for b in alone]
                  if refused and len(alone) <= len(refused) and all(n in refused for n in bare):
                      lost_now = alone
                      ok = True
                  else:
                      rec["import_losses"] = {
                          "refused": sorted(refused) if refused is not None else "not read",
                          "unpaired": [b.get("name") for b in alone][:10], "count": len(alone)}
      if ok:
          if reader:
              rec["step_reader"] = reader
              # which bodies this reader brought in (see _reread_failed_body)
              # (a body that came in may carry the name of the one it replaced: not in `fresh`)
              fast = ctx.setdefault("fast_imports", {})
              came, state_bodies = set(fresh), set(st.get("bodies") or [])
              for fb_, pair in zip(after, names2.pairs or []):
                  if pair and fb_.get("name") in state_bodies:
                      came.update(pair)
              for nm in came:
                  fast[nm] = inserts
          break
      if reader:
          rec["step_reader_failed"] = err or "bodies do not pair up"
    if not ok:
        del cmds[mark:]
        cmds.extend(saved)
        rec["frozen_state_tried"] = err or "bodies still do not pair up"
        if not err:
            # 20 Nov: say which bodies did not pair, as the lockstep check does
            try:
                rec["frozen_state_why"] = explain_mismatch(after, built, names2, groups2)[:6]
                rec["frozen_state_counts"] = {"fusion": len(after), "built": len(built),
                                              "matched": names2.matched}
            except Exception as e:
                rec["frozen_state_why"] = ["explain failed: {}".format(e)]
        return False
    was = rec.get("status")
    rec.update(status="frozen", commands=len(cmds) - mark, frozen_file=st["file"],
               frozen_because=(rec.get("reason") or "built, but not what Fusion had") if was != "translated"
               else "built, but not what Fusion had")
    rec.pop("reason", None)
    # note how far SolidCraft measures each newly imported body from Fusion (see vol_offset)
    off = vol_offset.setdefault(threading.get_ident(), {})
    by_name = {b.get("name"): b for b in built}
    for fb, pair in zip(after, names2.pairs or []):
        if pair and len(pair) == 1 and pair[0] in fresh and fb.get("volume_mm3"):
            v = (by_name.get(pair[0]) or {}).get("volume_mm3")
            if v is not None:
                # also 0: a new body may take the name of one that had an offset
                off[pair[0]] = (v - fb["volume_mm3"]) / v if v else 0.0
                if abs(off[pair[0]]) > 1e-12:
                    rec["volume_offsets"] = rec.get("volume_offsets", 0) + 1
    if rec.get("lockstep") and not rec["lockstep"].get("ok"):
        # what the step's own build got wrong, before Fusion's state replaced it
        rec["mismatch_before_freeze"] = rec["lockstep"]
    rec["lockstep"] = {"fusion_bodies": len(after), "built_bodies": len(built),
                       "matched": len(names2), "ok": True}
    if lost_now:
        import_lost.setdefault(threading.get_ident(), []).extend(
            (b.get("name"), _sig(b)) for b in lost_now)
        rec["lost_on_import"] = [b.get("name") for b in lost_now]
        rec["lockstep"]["fusion_bodies"] -= len(lost_now)
    ctx["built"], ctx["names"], ctx["groups"] = built, names2, groups2
    ctx["sc_tl_len"] = len(lockstep_timeline.get(threading.get_ident()) or [])
    return True


REREAD_MAX_BYTES = 3 * 2 ** 20   # state files read again with the default reader (see below)
REREAD_MISSES = 3      # reads again for a refused boolean that did not help, per design


def _reread_failed_body(err, cmds, ctx):
    """A feature refused because SolidCraft's check fails the body it works on, where that body
    came from a Fusion state read by the fast STEP reader: the commands with that state read by
    the default reader instead, or None. The two readers give the same bodies by Fusion's
    measure, but a body cadmpeg read can still fail SMLib's check, and then every later hole or
    extrude on it is refused (seen on mesh bases converted in Fusion). Tried once per import."""
    fast = ctx.get("fast_imports") or {}
    # 16 Dec: SolidCraft names the failing body in several ways: the body a feature works on,
    # a combine's tool ("fails body `Y` as it was"), or the body whose operation's result its
    # check refuses (a split or an extrude, "the first operand already fails it", or a result
    # that fails although the operands passed). A body brought in by an import step (a base
    # feature) counts as well as one from a frozen state.
    names = re.findall(r"body `([^`]+)` \(SMLib's check fails it as it was before this feature\)"
                       r"|SMLib's check fails body `([^`]+)` as it was before this feature"
                       r"|body `([^`]+)`: the operation failed: SMLib[^:]*: SMLib's check refuses the result",
                       err or "")
    hit = next((n for grp in names for n in grp if n and n in fast), None)
    if hit is None and "SMLib" in (err or "") and ctx.get("reread_misses", 0) < REREAD_MISSES:
        # 16 Dec: a boolean SolidCraft's kernel refuses on bodies cadmpeg read can build on the
        # default reader's reading of them ("a merged vertex needs tolerance ... to cover its
        # certified gaps" on a join and a split of one body). The bodies the refused command
        # names (target, tools, targets, face_body, body). On a converted mesh the default
        # reader's reading fails just the same, step after step (each a new frozen state):
        # after a few reads that did not help, a design is not read again this way.
        m = re.match(r"error: step (\d+) \(", err)
        k = int(m.group(1)) - 1 if m else -1
        p = (cmds[k].get("params") or {}) if 0 <= k < len(cmds) else {}
        named = []
        for key in ("target", "tools", "targets", "face_body", "body", "bodies"):
            v = p.get(key)
            named.extend(v if isinstance(v, list) else [v])
        hit = next((n for n in named if isinstance(n, str) and n in fast), None)
    if hit is None:
        return None
    old = fast[hit]
    for nm in [k for k, v in fast.items() if v is old]:
        del fast[nm]
    # 16 Dec: SolidCraft 0.66's default reader takes minutes for a large file, and every later
    # check of the design replays the import: one design with 7.5 MB states ran for over an
    # hour. A large state stays as the fast reader read it (the step is then frozen as before).
    sizes = [os.path.getsize((c.get("params") or {}).get("path") or "")
             for c in old if os.path.exists((c.get("params") or {}).get("path") or "")]
    if any(sz > REREAD_MAX_BYTES for sz in sizes):
        return None
    ids = {id(c) for c in old}
    at = [i for i, c in enumerate(cmds) if id(c) in ids]
    if not at:
        return None
    new = [_with_reader([c], None)[0] if id(c) in ids else c for c in cmds]
    # 16 Dec: the two readers name the bodies differently (cadmpeg after the file, the default
    # reader after the file's product), and the commands after the import name them (a
    # combine's target, an extrude's targets), so every such step failed to build again and the
    # body stayed as cadmpeg read it. The bodies the default reader brings in take the names
    # cadmpeg gave them, pair by pair in the order both readers list them, where each pair is
    # the same body by volume and box.
    cli = ctx.get("cli")
    if not cli:
        return new
    fast_in, slow_in = _import_bodies(cli, cmds, at), _import_bodies(cli, new, at)
    if fast_in is None or slow_in is None or len(fast_in) != len(slow_in):
        return None
    renames = []
    for (fn, fm), (sn, sm) in zip(fast_in, slow_in):
        if not fm or not sm or not _same_measure(fm, sm):
            return None
        if fn != sn:
            renames.append((sn, fn))
    if renames:
        k = at[-1] + 1
        tmp = ["reread #{}".format(j) for j in range(len(renames))]
        new[k:k] = ([{"command": "body.rename", "params": {"body": s, "name": t}}
                     for (s, _), t in zip(renames, tmp)] +
                    [{"command": "body.rename", "params": {"body": t, "name": f}}
                     for (_, f), t in zip(renames, tmp)])
    return new


def _import_bodies(cli, cmds, at):
    """The bodies the imports at positions `at` bring in, in the order SolidCraft lists them, each
    with its measure: [(name, measure or None)], or None where the script up to them fails."""
    probe = cmds[:at[-1] + 1] + [{"command": "inspect.measure", "params": {}}]
    # --allow-errors: a frozen step's leftover feature may fail in the replay (as in lockstep)
    res, err = _cli_json(cli, ["run", "--results", "--allow-errors"], probe)
    if err or not isinstance(res, list) or len(res) != len(probe):
        return None
    meas = {b.get("name"): b for b in (res[-1] or {}).get("bodies") or [] if isinstance(b, dict)}
    return [(n, meas.get(n)) for i in at for n in ((res[i] or {}).get("created_bodies") or [])]


def _same_measure(a, b):
    """Two readings of one body: the same volume and box, within what two readers differ by."""
    va, vb = a.get("volume_mm3"), b.get("volume_mm3")
    if va is None or vb is None or abs(va - vb) > max(1e-2, 1e-3 * abs(va)):
        return False
    ba, bb = a.get("bbox") or {}, b.get("bbox") or {}
    try:
        return all(abs(ba[k][i] - bb[k][i]) <= 0.05 for k in ("min", "max") for i in range(3))
    except (KeyError, IndexError, TypeError):
        return False


REPAIR_MAX = 8     # open bodies one design's end result has repaired (see below)
REPAIR_BUILDS = 4  # builds spent on it: a big assembly's build takes minutes
REPAIR_GAP_MM = 0.01   # free edges sewn only this close: the tolerance Fusion writes its STEP files with


def repair_open_bodies(cli, cmds, fusion, built):
    """22 Dec: the rebuilt bodies that stand for a Fusion solid but came in from Fusion's STEP
    file open (no volume), closed by SolidCraft's `body.repair`, which sews free edges that
    pair up within 0.01 mm (the tolerance of Fusion's STEP files, and the width below which both
    readers already leave a face out and make its two sides one edge) and adds no face
    (`patch_holes` stays off). Both STEP readers of
    SolidCraft 0.68 leave such a body open when a face of Fusion's has a loop that encloses no
    area (a sliver of a bought part: 3 of 990 faces); the faces next to it then have edges
    that lie within a few thousandths of a millimetre of each other, and sewing them gives the
    body Fusion's volume (2,638.3151 mm3 for Fusion's 2,638.3149). Since 19 Dec an open body
    never stands for a Fusion solid in the judgement of the end result, so one such body cost a
    design its grade.
    Only bodies paired with a Fusion solid by extent, whose name is the only one of its kind,
    are tried. A repair SolidCraft refuses is left out (a body whose free edges bound a hole is
    refused: a face is missing, and patching one in would make geometry Fusion does not have).
    A repair is kept only where its body comes out closed and pairs with its Fusion solid under
    the end-result rule, and every other body is as it was.
    -> (commands, bodies, record) with the repairs; (None, None, record) where none is kept;
    None where there is nothing to repair"""
    if not cli or not fusion or not built or match_bodies(fusion, built, closed=True)[1]:
        return None
    names, _ok, _g = match_bodies(fusion, built)
    count = collections.Counter(b.get("name") for b in built)
    by = {b.get("name"): b for b in built}
    want = [pair[0] for fb, pair in zip(fusion, names.pairs or [])
            if pair and len(pair) == 1 and fb.get("volume_mm3") and fb.get("solid") is not False
            and (by.get(pair[0]) or {}).get("volume_mm3") is None and count[pair[0]] == 1]
    if not want:
        return None
    rec = {"open": len(want), "tried": min(len(want), REPAIR_MAX)}
    tries, refused = want[:REPAIR_MAX], []

    def same(a, b):
        # a build measures a body it did not touch the same, up to the last bits of a sum
        va, vb = a.get("volume_mm3"), b.get("volume_mm3")
        if a.get("faces") != b.get("faces") or (va is None) != (vb is None):
            return False
        if va is not None and abs(va - vb) > 1e-9 * max(1.0, abs(va)):
            return False
        ba, bb = a.get("bbox") or {}, b.get("bbox") or {}
        try:
            return all(abs(ba[k][i] - bb[k][i]) <= 1e-6 for k in ("min", "max") for i in range(3))
        except (KeyError, IndexError, TypeError):
            return ba == bb

    before = {b.get("name"): b for b in built}
    for _ in range(REPAIR_BUILDS):
        if not tries:
            break
        new = cmds + [{"command": "body.repair", "params": {"body": nm, "gap": REPAIR_GAP_MM}}
                      for nm in tries]
        now, err = lockstep(cli, new)
        if err:
            m = re.match(r"error: step (\d+) \(", err)
            k = int(m.group(1)) - 1 - len(cmds) if m else -1
            if not 0 <= k < len(tries):
                rec["error"] = err[:200]
                tries = []
                break
            refused.append(err[:200])
            del tries[k]
            continue
        nb = {b.get("name"): b for b in now}
        cn, _ok2, _g2 = match_bodies(fusion, now, closed=True)
        paired = {p[0] for p in cn.pairs or [] if p and len(p) == 1}
        bad = [nm for nm in tries if nm not in nb or nb[nm].get("volume_mm3") is None or nm not in paired]
        others_same = (len(now) == len(built) and
                       all(nm in tries or (nm in nb and same(nb[nm], b)) for nm, b in before.items()))
        if not others_same:
            rec["error"] = "a repair changed other bodies"
            tries = []
            break
        if bad:
            tries = [nm for nm in tries if nm not in bad]
            refused.extend("{} not closed or not Fusion's".format(nm) for nm in bad)
            continue
        rec["repaired"] = len(tries)
        if refused:
            rec["refused"] = refused[:6]
        return new, now, rec
    if refused:
        rec["refused"] = refused[:6]
    rec["repaired"] = 0
    return None, None, rec


def other_export(cli, cmds, export_step, fusion):
    """1 Jan: the import of a design without history from the STEP file of the safety export, where
    the file of its final state does not give Fusion's bodies. Fusion does not write a body the
    same way twice: the final state of one bought part, read again a month later, had 5 of 3,090
    edges fewer, and SolidCraft left the body open (no volume); the export of the same version
    closes. The export holds the visible bodies only, so it is taken only where it pairs with all
    of Fusion's bodies under the end-result rule.
    -> (commands, bodies, reader or None) or None"""
    plain = [{"command": "file.insert_step", "params": {"path": export_step}}] + cmds[1:]
    for reader in ([STEP_READER, None] if STEP_READER else [None]):
        new = _with_reader(plain, reader) if reader else plain
        built, err = lockstep(cli, new)
        if not err and match_bodies(fusion, built, closed=True)[1]:
            return new, built, reader
    return None


def _created_component_ids(cli, cmds):
    """The ids SolidCraft gives the components the script creates. -> {name: id}; a name
    created twice is left out (its id would be a guess)."""
    # --allow-errors: a frozen step's leftover feature may fail in the replay (as in lockstep)
    res, err = _cli_json(cli, ["run", "--results", "--allow-errors"], cmds)
    if err or not isinstance(res, list) or len(res) != len(cmds):
        return {}
    ids, seen = {}, collections.Counter()
    for c, r in zip(cmds, res):
        if c.get("command") == "component.create" and isinstance(r, dict) and r.get("component") is not None:
            name = (c.get("params") or {}).get("name")
            seen[name] += 1
            ids[name] = r["component"]
    return {n: i for n, i in ids.items() if seen[n] == 1}


def finish_structure(cmds, ctx, cli):
    """Crosslink 2026-11-15 (evening): give the finished rebuild Fusion's structure.

    After the last step, every rebuilt body that is paired with a Fusion body goes into the
    component Fusion had it in (if the script made that component) and takes Fusion's body
    name. Done at the end, not along the way, so no step in between has to find a body in
    another component. Each of the two is built once and dropped again if the engine refuses.
    """
    fusion, names, groups = ctx.get("fusion_bodies") or [], ctx.get("names") or {}, ctx.get("groups") or {}
    built = {b.get("name") for b in ctx.get("built") or []}
    count = collections.Counter(b.get("name") for b in fusion)
    comps = ctx.get("components") or set()
    report = {"components": sorted(comps)}

    # Crosslink 2026-11-16: a rename at the end can change the bodies. The script names bodies
    # in its earlier commands, and with the new name in place one of them finds another body
    # (a pillar: one body of 5,073 mm3 became two after `body.rename` to "Body1"). So
    # the bodies are measured before, and a move or rename that changes them is taken back.
    def shapes(bodies):
        return sorted((b.get("faces") or 0, round(b.get("volume_mm3") or 0.0, 2),
                       tuple(round(v, 3) for k in ("min", "max")
                             for v in ((b.get("bbox") or {}).get(k) or [])))
                      for b in bodies or [])

    before, err0 = lockstep(cli, cmds)
    if err0:
        return report
    want_shapes = shapes(before)

    def unchanged(now):
        return shapes(now) == want_shapes

    by_comp = {}
    for fb in fusion:
        n = fb.get("name")
        if count[n] == 1 and n in names and fb.get("component") in comps:
            by_comp.setdefault(fb["component"], []).extend(groups.get(n) or [names[n]])
    # A component the engine cannot tell apart by name (an imported state brought one of the
    # same name) is left out and the others tried again.
    for _ in range(6):
        if not by_comp:
            break
        mark = len(cmds)
        for comp in sorted(by_comp, key=str):
            cmds.append({"command": "component.move_bodies",
                         "params": {"bodies": by_comp[comp], "component": comp}})
        now, err = lockstep(cli, cmds)
        if not err and not unchanged(now):
            del cmds[mark:]
            report["move_error"] = "moving bodies into components changed the bodies"
            break
        if not err:
            report["bodies_moved"] = sum(len(v) for v in by_comp.values())
            report.pop("move_error", None)
            break
        del cmds[mark:]
        report["move_error"] = err
        bad = set(re.findall(r"`([^`]+)`", err.split("component.move_bodies", 1)[-1]))
        # Crosslink 2026-11-30: an imported state can bring a component of the same name as one
        # the script made ("ambiguous component ...; use a numeric component ID"). The script's
        # own component.create answers with its id, which the replay gives it again: move into
        # that id instead of leaving the component out.
        if "ambiguous component" in err and any(isinstance(c, str) and c in bad for c in by_comp):
            ids = _created_component_ids(cli, cmds)
            swapped = {c: ids[c] for c in by_comp if isinstance(c, str) and c in bad and c in ids}
            if swapped:
                by_comp = {swapped.get(c, c): v for c, v in by_comp.items()}
                report["components_by_id"] = len(swapped)
                continue
        hit = [c for c in by_comp if c in bad]
        if not hit:
            break
        for c in hit:
            by_comp.pop(c)

    # A name a removed body had is still held by its Remove feature and cannot be given again.
    gone = {b for c in cmds if c["command"] == "solid.remove" for b in c["params"].get("bodies") or []}
    renames = [(names[n], n) for n in sorted(count) if count[n] == 1 and n in names
               and n not in groups and names[n] != n and n not in built and n not in gone
               and names[n] not in gone]
    # One refused name must not cost the others: the engine names the body it refuses (a name
    # an earlier, removed body still holds, for one), that rename is left out and the rest tried
    # again, a few times at most.
    for _ in range(5):
        if not renames:
            break
        mark = len(cmds)
        for old, new in renames:
            cmds.append({"command": "body.rename", "params": {"body": old, "name": new}})
        now, err = lockstep(cli, cmds)
        if not err and not unchanged(now):
            # find the renames that leave the bodies alone, one at a time
            del cmds[mark:]
            kept = []
            for old, new in renames[:12]:
                cmds.append({"command": "body.rename", "params": {"body": old, "name": new}})
                now, err = lockstep(cli, cmds)
                if err or not unchanged(now):
                    cmds.pop()
                else:
                    kept.append((old, new))
            report["bodies_renamed"] = len(kept)
            report["renames_dropped_changing_bodies"] = len(renames) - len(kept)
            break
        if not err:
            report["bodies_renamed"] = len(renames)
            report.pop("rename_error", None)
            break
        del cmds[mark:]
        report["rename_error"] = err
        bad = set(re.findall(r"`([^`]+)`", err.split("body.rename", 1)[-1])) - {"body.rename"}
        kept = [(o, n) for o, n in renames if o not in bad and n not in bad]
        if len(kept) == len(renames):
            break
        report["names_kept_from_rebuild"] = report.get("names_kept_from_rebuild", 0) + len(renames) - len(kept)
        renames = kept
    return report


HANDLERS = {
    "Sketch": emit_sketch,
    "ExtrudeFeature": emit_extrude,
    "FilletFeature": emit_fillet,
    "ChamferFeature": emit_chamfer,
    "ShellFeature": emit_shell,
    "DraftFeature": emit_draft,
    "RevolveFeature": emit_revolve,
    "OffsetFacesFeature": emit_offset_faces,
    "BoxFeature": emit_box,
    "CylinderFeature": emit_cylinder,
    "MoveFeature": emit_move,
    "CombineFeature": emit_combine,
    "HoleFeature": emit_hole,
    "RemoveFeature": emit_remove,
    "DeleteFaceFeature": emit_delete_face,
    "ScaleFeature": emit_scale,
    "MirrorFeature": emit_mirror,
    "SplitBodyFeature": emit_split,
    "CopyPasteBody": emit_copy_body,
    "RectangularPatternFeature": emit_rect_pattern,
    "CircularPatternFeature": emit_circ_pattern,
    "LoftFeature": emit_loft,
    "ThreadFeature": emit_thread,
    "PipeFeature": emit_pipe,
    "SweepFeature": emit_sweep,
    "PathPatternFeature": emit_path_pattern,
    "FlangeFeature": emit_flange,
    "Joint": emit_joint,
    "MotionLink": emit_joint,
    "SphereFeature": emit_sphere,
    "TorusFeature": emit_torus,
    "Feature": emit_untyped,
    "Occurrence": emit_occurrence,
    "Snapshot": emit_snapshot,
    "BaseFeature": emit_state_step,
    "DeriveFeature": emit_state_step,
    "ConstructionPlane": emit_carried,
    "ConstructionAxis": emit_carried,
    "ConstructionPoint": emit_carried,
}


def _same_bodies(a, b):
    """Two body lists that are the same bodies (name, component, volume)."""
    def sig(lst):
        return sorted(((x.get("name") or ""), (x.get("component") or ""), x.get("volume_mm3") or 0.0)
                      for x in lst if isinstance(x, dict) and x.get("solid") is not False)
    sa, sb = sig(a), sig(b)
    return len(sa) == len(sb) and all(
        x[0] == y[0] and x[1] == y[1] and abs(x[2] - y[2]) <= 1e-6 * max(abs(x[2]), abs(y[2]), 1.0)
        for x, y in zip(sa, sb))


def saved_marker(doc):
    """Crosslink 2026-11-30: (steps active when the design was saved, source) when Fusion's
    timeline marker was not at the end, else None.

    The extractor records the marker (`marker_position`). For a timeline read before it did,
    the marker is found from the bodies: the final state (`final_bodies`, read at the saved
    marker) differs from the state after the last step but equals the state after an earlier
    one. Steps that change no body (a sketch) cannot be told apart there, so the marker is put
    after the last of them, which builds the same bodies.
    """
    tl = doc.get("timeline") or []
    m = doc.get("marker_position")
    if isinstance(m, int) and not isinstance(m, bool):
        return (m, "recorded") if 0 <= m < len(tl) else None
    fb = doc.get("final_bodies")
    if not isinstance(fb, list) or not fb or not tl:
        return None
    measured = [i for i, s in enumerate(tl) if isinstance(s.get("bodies_after"), list)]
    if not measured or measured[-1] != len(tl) - 1 or _same_bodies(tl[-1]["bodies_after"], fb):
        return None
    hits = [i for i in measured if _same_bodies(tl[i]["bodies_after"], fb)]
    return (hits[-1] + 1, "inferred from the final bodies") if hits else None


def disambiguate_bodies(doc):
    """Crosslink 2026-11-15 (evening): give bodies that share a name across components a name
    of their own ("Body1 [Lid]"). Fusion only keeps body names apart inside a component; the
    rebuild pairs bodies by name, and "Body1" of two components was one entry there
    (Skadis Tray: "a body cannot be combined with itself"). -> how many names were split"""
    where = {}

    def walk(o, fn):
        if isinstance(o, dict):
            if isinstance(o.get("name"), str) and isinstance(o.get("component"), str) and \
                    ("bbox_mm" in o or "solid" in o) and "entity" not in o:
                fn(o)
            for v in o.values():
                walk(v, fn)
        elif isinstance(o, list):
            for v in o:
                walk(v, fn)

    walk(doc.get("timeline") or [], lambda b: where.setdefault(b["name"], set()).add(b["component"]))
    shared = {n for n, comps in where.items() if len(comps) > 1}

    def rename(b):
        if b["name"] in shared:
            b["name"] = "{} [{}]".format(b["name"], b["component"])

    if shared:
        walk(doc.get("timeline") or [], rename)
    return len(shared)


def translate(doc, with_constraints=True, cli=None):
    """Timeline document -> (command script, coverage report)."""
    # before the renaming below, which leaves `final_bodies` as they are
    marker = saved_marker(doc)
    shared_names = disambiguate_bodies(doc)
    cmds = []
    steps = []
    cmd_end = []      # len(cmds) after each step
    ctx = {"sketches": set(), "constraints": with_constraints, "cli": cli,
           "src_dir": doc.get("_dir"), "timeline": doc.get("timeline") or [], "own_stem": doc.get("_stem")}
    vol_offset[threading.get_ident()] = {}
    import_lost[threading.get_ident()] = []

    # Fusion's auto-named model parameters ("d4") are driven by features, not set by hand, so
    # they cannot be re-created as inputs. Where a user parameter leans on one, substitute its
    # measured value: the number survives even though the link to the feature does not.
    model = {m["name"]: m for m in doc.get("model_parameters", []) if m.get("name")}
    user_names = {p["name"] for p in doc.get("parameters", [])}
    substituted = {}

    def resolve(expression):
        if not expression:
            return expression, []
        used = []

        def sub(m):
            tok = m.group(0)
            if tok in user_names or tok in UNITS or tok not in model:
                return tok
            val = model[tok].get("value")
            if val is None:
                return tok
            used.append(tok)
            # Fusion reports lengths in centimetres; parameters here are written in mm.
            unit = (model[tok].get("unit") or "").strip()
            return "({} {})".format(round(val * (10.0 if unit in CM_UNITS else 1.0), 9),
                                    "mm" if unit in CM_UNITS else unit).rstrip() \
                if unit else "({})".format(round(val, 9))

        return re.sub(r"\b[A-Za-z_]\w*\b", sub, fusion_units(expression)), used

    for p in order_parameters(doc.get("parameters", [])):
        expression, used = resolve(p["expression"])
        prm = {"name": p["name"], "expression": expression}
        # An empty unit is Fusion's unitless parameter (a count, a factor). Left out, SolidCraft
        # takes a bare number as a length: "numX - 1" is then refused as a pattern count, and
        # "(numX * 25) * 1 mm" becomes an area and the parameter is refused.
        if p.get("unit") is not None:
            prm["unit"] = p["unit"]
        if p.get("comment"):
            prm["comment"] = p["comment"]
        if used:
            substituted[p["name"]] = used
        cmds.append({"command": "parameters.add", "params": prm})

    # Fusion names every sketch dimension ("d1") and a change of the design goes through that
    # name. SolidCraft names its own feature inputs and dimensions d1, d2, … as it makes them,
    # so an extrude made before the sketch would take "d1" and a change of d1 would reach the
    # extrude. Reserve Fusion's names first, as parameters holding the dimension's expression;
    # the sketch dimensions then use them (emit_sketch_relations), and SolidCraft's own names
    # go round them.
    dim_names = []
    if with_constraints:
        seen = set(user_names)
        for step in doc.get("timeline", []):
            for d in ((step.get("sketch") or {}).get("dimensions") or []):
                nm, ex = d.get("name"), d.get("expression")
                if not nm or not ex or nm in seen or not d.get("refs") \
                        or not re.match(r"^[A-Za-z_]\w*$", nm):
                    continue
                seen.add(nm)
                expression, _used = resolve(ex)
                cmds.append({"command": "parameters.add", "params": {
                    "name": nm, "expression": expression,
                    "comment": "sketch dimension {} in Fusion".format(nm)}})
                dim_names.append(nm)

    # Crosslink 2026-11-15 (night): a parameter the engine refuses ("cannot add a length and
    # a ...") made every later build of the script fail, so not one step of such a design could
    # be checked (LCD_ender_mount: 2 of 25). Build the parameters alone first and leave out the
    # ones that are refused; what used them falls back to its measured value or fails by itself.
    dropped_params = []
    if cli and cmds:
        for _ in range(600):
            _b, err = lockstep(cli, cmds)
            m = re.search(r"step (\d+) \(parameters\.add\)", err or "")
            if not m or not (1 <= int(m.group(1)) <= len(cmds)):
                break
            bad = cmds.pop(int(m.group(1)) - 1)
            dropped_params.append({"name": bad["params"].get("name"),
                                   "expression": bad["params"].get("expression"), "error": err[:160]})
    present = {c["params"].get("name") for c in cmds if c["command"] == "parameters.add"}
    ctx["reserved_dims"] = {n for n in dim_names if n in present}
    ctx["param_cmds"] = list(cmds)
    # a refused dimension name is not a refused design parameter: report the two apart
    dims_refused = [d for d in dropped_params if d["name"] in set(dim_names)]
    dropped_params = [d for d in dropped_params if d["name"] not in set(dim_names)]

    ctx["occ_turns"] = {}
    places = occurrence_places(doc, ctx["occ_turns"])
    ctx["occ_worlds"] = occurrence_worlds(doc)
    for pos, step in enumerate(doc.get("timeline", [])):
        kind = step.get("entity") or "unknown"
        rec = {"index": step.get("index"), "name": step.get("name"), "entity": kind}

        if step.get("suppressed"):
            # Crosslink 20 Dec: written and switched off as in Fusion where that builds and
            # matches (_switched_off), else left out as before
            off = _switched_off(step, pos, places, cmds, ctx, cli)
            if off is not None:
                rec.update(off)
            else:
                rec.update(status="skipped", reason="suppressed in Fusion",
                           switch_off_failed=ctx.pop("switch_off_failed", None))
            if off is not None and isinstance(step.get("bodies_after"), list):
                ctx["fusion_bodies"] = _without_lost(
                    [b for b in step["bodies_after"] if b.get("solid") is not False])
            steps.append(rec)
            cmd_end.append(len(cmds))   # one entry per step: the marker roll counts on it
            continue

        st0 = step.get("state_step") or {}
        if st0.get("covered_by") is not None:
            # Crosslink 2026-11-21 (schema 26, mesh base): a step before the last mesh step of
            # a design that was modelled on top of a converted mesh. Fusion's state after that
            # step holds what this one made; the step itself has no recipe here.
            rec.update(status="frozen", frozen_file=None,
                       left_out="in the mesh base state of step {}".format(st0["covered_by"]))
            steps.append(rec)
            cmd_end.append(len(cmds))
            continue

        handler = None if st0.get("mesh_base") else HANDLERS.get(kind)
        # Crosslink 17 Dec: a step Fusion marks as failed that changed nothing (_failed_no_op)
        noop = None if st0.get("mesh_base") else _failed_no_op(step, ctx)
        if noop is not None:
            handler = lambda _s, _o, _c, _d=noop: dict(_d)
        mark = len(cmds)
        # what stands before this step: a frozen state undoes the step, and then only these exist
        ctx["built_before"] = ctx.get("built")
        detail = {}
        checked_now = False
        try:
            ctx["out"] = cmds
            if handler is None:
                # no recipe for this kind of step; a frozen state may still stand in for it below
                if st0.get("mesh_base"):
                    raise Skip("mesh base: the model after the mesh steps comes from Fusion")
                raise Skip("no mapping for {} yet".format(kind))
            # A step of a component placed elsewhere is written in the design's coordinates
            # (see occurrence_places); the step as before stays as the fallback.
            place = places.get(pos) if kind in PLACED_KINDS and noop is None else None
            wstep = placed_step(step, place[0]) if place else None
            old = None
            if wstep is not None and kind != "Sketch":
                scratch = []
                try:
                    old = (handler(step, scratch, ctx) or {}, scratch)
                except Skip:
                    old = None
            placed = None
            if wstep is not None:
                try:
                    placed = _placed_emit(handler, wstep, cmds, ctx)
                    rec["occurrence_place"] = place[1]
                except Skip as e:
                    del cmds[mark:]
                    rec["occurrence_place_failed"] = str(e)
                    old = None
            detail = placed if placed is not None else (handler(step, cmds, ctx) or {})
            rec.update(status="carried" if detail.get("carried") else "translated",
                       commands=len(cmds) - mark,
                       **{k: v for k, v in detail.items()
                          if k not in ("fallback", "fallbacks", "strict_ways", "kernel_ways",
                                       "faces_ways")})
            if cli and not detail.get("fallback") and not detail.get("carried"):
                aimed = _with_targets(step, cmds[mark:], ctx)
                if aimed:
                    detail["fallback"] = list(cmds[mark:])
                    cmds[mark:] = aimed
                    rec["targets_from_fusion"] = len(next(
                        c["params"]["targets"] for c in aimed if "targets" in (c.get("params") or {})))
            if old is not None:
                o_detail, o_cmds = old
                o_aimed = _with_targets(step, o_cmds, ctx) if cli and not o_detail.get("fallback") else None
                o_ways = ([o_cmds, o_detail["fallback"]] if o_detail.get("fallback")
                          else [o_aimed, o_cmds] if o_aimed else [o_cmds])
                chain = [detail["fallback"]] if detail.get("fallback") else []
                rec["occurrence_place_ways"] = 1 + len(chain)
                for way in o_ways:
                    if way != cmds[mark:] and way not in chain:
                        chain.append(list(way))
                detail.pop("fallback", None)
                if chain:
                    detail["fallbacks"] = chain
        except Skip as e:
            del cmds[mark:]  # never leave half a feature behind
            rec.update(status="untranslated", reason=str(e))
        except Exception as e:
            del cmds[mark:]
            rec.update(status="error", reason="{}: {}".format(type(e).__name__, e))

        # Crosslink 2026-11-15, lockstep: build after every translated step and compare with
        # what Fusion had at the same point. That names the step that goes wrong instead of
        # leaving a wrong final volume, tells which rebuilt body is which Fusion body (later
        # steps refer to bodies by name), and a step the engine refuses is taken out again so
        # the script as a whole still builds.
        # A handler may offer a second way to write its step ("fallback"): the first one follows
        # the parameters further, the second is the plain one. The second is taken when the
        # first does not build or does not match Fusion here. A handler with more than one other
        # way gives them in order as "fallbacks"; each is tried in turn while the last did not.
        saved = (ctx.get("sc_tl_len", 0), ctx.get("built"), ctx.get("names"), ctx.get("groups"))
        # A step that does not match may still be right: a sketch dimension can change which of
        # two faces in one plane the engine resolves a later pick to (a Press Pull then pulls the
        # wrong face). So it is built once more with the relations of the sketches before it left
        # out, and if that matches, with those of the nearest sketch alone. A try that does not
        # help puts everything back as it was.
        ctx_keys = ("sc_tl_len", "built", "names", "groups")

        def snap():
            return {"rec": dict(rec), "cmds": list(cmds), "mark": mark, "cmd_end": list(cmd_end),
                    "checked_now": checked_now,
                    "ctx": {k: ctx.get(k) for k in ctx_keys},
                    "sc_sketch": dict(ctx.get("sc_sketch") or {}),
                    "sc_features": dict(ctx.get("sc_features") or {}),
                    "sketches": set(ctx.get("sketches") or ())}

        def restore(s):
            rec.clear()
            rec.update(s["rec"])
            cmds[:] = s["cmds"]
            cmd_end[:] = s["cmd_end"]
            ctx.update(s["ctx"])
            ctx["sc_sketch"], ctx["sc_features"] = dict(s["sc_sketch"]), dict(s["sc_features"])
            ctx["sketches"] = set(s["sketches"])
            return s["mark"], s["checked_now"]

        pre = snap() if cli and ctx.get("rel_spans") else None
        rel_queue = rel_current = rel_good = rel_failed = rel_winner = rel_queue_all = None
        rel_singles = []
        step_cmds = None
        fb_next = 0
        # 19 Dec: the ways that built but did not match, by how many of Fusion's bodies each
        # matched (see below where none matches)
        first_way, way_matched, settled = list(cmds[mark:]), [], False
        kernel_refused = False
        while True:
            tried = list(cmds[mark:])
            if cli and rec.get("status") == "translated" and len(cmds) > mark:
                built, err = lockstep(cli, cmds)
                again = _reread_failed_body(err, cmds, ctx) if err else None
                if again is not None:
                    built2, err2 = lockstep(cli, again)
                    if not err2:
                        cmds[:] = again
                        built, err = built2, None
                        rec["state_reread"] = "default STEP reader"
                    else:
                        ctx["reread_misses"] = ctx.get("reread_misses", 0) + 1
                if err:
                    del cmds[mark:]
                    rec.update(status="build-failed", reason=err)
                    _note_features(step, None, ctx)
                    if kind == "Sketch":
                        # a later feature must not reach for a sketch that is not in the script
                        nm = (step.get("sketch") or {}).get("name")
                        ctx["sketches"].discard(nm)
                        (ctx.get("sc_sketch") or {}).pop(nm, None)
                else:
                    # Which of the rebuild's features this step became: a later pattern names them.
                    tl = lockstep_timeline.get(threading.get_ident()) or []
                    seen = ctx.setdefault("sc_tl_len", 0)
                    made = [t.get("name") for t in tl[seen:] if t.get("type") != "Sketch" and t.get("name")]
                    if kind == "Sketch":
                        # The engine's own name for the sketch. Counting sketch.create is not
                        # enough: an extrude of faces makes a sketch of its own, and every later
                        # sketch was then one off (a feature took the wrong sketch's profiles).
                        sks = [t.get("name") for t in tl[seen:] if t.get("type") == "Sketch"]
                        nm = (step.get("sketch") or {}).get("name")
                        if sks and sks[-1] and nm in (ctx.get("sc_sketch") or {}):
                            ctx["sc_sketch"][nm] = sks[-1]
                    ctx["sc_tl_len"] = len(tl)
                    if made:
                        _note_features(step, made, ctx)
                    if detail.get("drop_doubles"):
                        # A late import whose file holds the whole model: of the bodies that just
                        # came in, those that are bodies Fusion already had before this step are
                        # doubles of what the script built itself. Take them out again.
                        old = {b.get("name") for b in ctx.get("built") or []}
                        fresh = [b for b in built if b.get("name") not in old]
                        dn, _, dg = match_bodies(ctx.get("fusion_bodies") or [], fresh)
                        doubles = sorted({b for n in dn for b in (dg.get(n) or [dn[n]])})
                        if doubles:
                            cmds.append({"command": "solid.remove", "params": {"bodies": doubles}})
                            built2, err2 = lockstep(cli, cmds)
                            if err2:
                                cmds.pop()
                            else:
                                built = built2
                                rec["doubles_removed"] = len(doubles)
                    fast_in = [c for c in cmds[mark:] if c.get("command") == "file.insert_step"
                               and (c.get("params") or {}).get("reader")]
                    if fast_in:
                        # an import step read by the fast reader: its bodies may be read again
                        # by the default one if SolidCraft's check fails them (_reread_failed_body)
                        had = {b.get("name") for b in saved[1] or []}
                        for b in built:
                            if b.get("name") not in had:
                                ctx.setdefault("fast_imports", {})[b.get("name")] = fast_in
                    ctx["built"] = built
                    fb = step.get("bodies_after")
                    if isinstance(fb, list):
                        checked_now = True
                        fb = _without_lost([b for b in fb if b.get("solid") is not False])
                        names, ok, groups = match_bodies(fb, built)
                        if (not ok and kind.endswith("PatternFeature") and len(built) > len(fb)
                                and names.matched == len(fb)):
                            # Fusion lets single instances of a pattern be switched off, and the
                            # timeline does not say which. Every Fusion body has its partner, so
                            # the bodies left over are those instances: take them out again.
                            used = {b for n in names for b in (groups.get(n) or [names[n]])}
                            extra = [b.get("name") for b in built if b.get("name") not in used]
                            cmds.append({"command": "solid.remove", "params": {"bodies": extra}})
                            built2, err2 = lockstep(cli, cmds)
                            if err2:
                                cmds.pop()
                            else:
                                built = built2
                                names, ok, groups = match_bodies(fb, built)
                                rec["pattern_instances_removed"] = len(extra)
                        ctx["names"] = names
                        ctx["groups"] = groups
                        strict = None
                        if ok and fb_next in (detail.get("strict_ways") or ()):
                            strict = change_differs(ctx.get("fusion_bodies"), fb, saved[1],
                                                    saved[2] or {}, saved[3], built, names, groups)
                            ok = not strict
                        if ok and fb_next in (detail.get("faces_ways") or ()):
                            strict = faces_change_differs(ctx.get("fusion_bodies"), fb, saved[1],
                                                          saved[2] or {}, saved[3], built, names,
                                                          groups)
                            ok = not strict
                        rec["lockstep"] = {"fusion_bodies": len(fb), "built_bodies": len(built),
                                           "matched": names.matched, "ok": ok}
                        if strict:
                            rec["lockstep"]["why"] = [strict]
                        elif not ok:
                            rec["lockstep"]["why"] = explain_mismatch(fb, built, names, groups)
            failed = rec.get("status") == "build-failed" or bool(
                rec.get("lockstep") and not rec["lockstep"]["ok"])
            if rec.get("status") == "build-failed" and KERNEL_REFUSAL.search(rec.get("reason") or "") \
                    and not INPUT_FAILS_CHECK.search(rec.get("reason") or ""):
                kernel_refused = True
            alts = detail.get("fallbacks") or (
                [detail["fallback"]] if detail.get("fallback") is not None else [])
            if failed and kernel_refused and fb_next >= len(alts) and detail.get("kernel_ways") \
                    and rel_queue is None:
                # Crosslink 19 Dec: the kernel refused the step: other ways to write the same
                # step that avoid what it refused, tried last and only then (see
                # _drilled_tip_first)
                kw = [w for w in detail.pop("kernel_ways") if w not in alts]
                if kw:
                    # another operation than Fusion's: what it changes must be what Fusion's
                    # changed, in volume and in faces (way k is tried as fb_next k + 1)
                    at = list(range(len(alts) + 1, len(alts) + 1 + len(kw)))
                    detail["strict_ways"] = list(detail.get("strict_ways") or []) + at
                    detail["faces_ways"] = at
                    alts = alts + kw
                    detail.pop("fallback", None)
                    detail["fallbacks"] = alts
                    rec["kernel_ways"] = len(kw)
            if failed and rel_queue is None and not settled and rec.get("lockstep") \
                    and fb_next not in (detail.get("faces_ways") or ()):
                # (a kernel way is another operation than Fusion's: never kept unmatched)
                way_matched.append((rec["lockstep"]["matched"], fb_next))
            alt = alts[fb_next] if fb_next < len(alts) and rel_queue is None and not settled else None
            if (cli and alt is None and failed and rel_queue is None and not settled
                    and rec.get("lockstep") and len(way_matched) > 1):
                # 19 Dec: no way matches, and the last one was kept, whatever it built. Where
                # an earlier step already left the rebuild apart from Fusion (a linked component
                # that came without its bodies), every way fails the check, so a step took its
                # last way: an extrude from its profile plane, 30 mm off where its first way
                # matched its body, and the patterns of that body after it found no partner.
                # The way that matched most of Fusion's bodies is built again and kept (the
                # first of them on a tie); with no more matched than the last, the last stays.
                top = max(m for m, _ in way_matched)
                best = min(k for m, k in way_matched if m == top)
                if top > rec["lockstep"]["matched"]:
                    settled = True
                    del cmds[mark:]
                    cmds.extend(first_way if best == 0 else alts[best - 1])
                    ctx["sc_tl_len"], ctx["built"], ctx["names"], ctx["groups"] = saved
                    for k in ("reason", "lockstep"):
                        rec.pop(k, None)
                    rec["status"] = "translated"
                    rec["fallbacks_used"] = fb_next = best
                    if len(alts) > 1:
                        rec["fallback_used"] = best
                    rec["way_kept"] = "matched {} of Fusion's bodies, the last way {}".format(
                        top, way_matched[-1][0])
                    checked_now = False
                    continue
            if not (cli and alt is not None and failed):
                # ---- the relations retry (see above) ----
                if rel_queue is None:
                    spans = []
                    if failed and pre is not None and tried and _picks_faces(tried) and \
                            ctx.get("rel_retries", 0) < RELATIONS_RETRY_BUDGET:
                        # Only the nearest sketches: taking out relations far back makes the
                        # engine replay everything after them (on a design of 2,400 bodies that
                        # made the whole translation more than twice as slow).
                        lo = max(0, mark - RELATIONS_RETRY_REACH)
                        near = {id(c) for c in cmds[lo:mark]}
                        spans = [s for s in ctx.get("rel_spans") or []
                                 if s["cmds"] and id(s["cmds"][0]) in near][-RELATIONS_RETRY_SINGLE:]
                    if not spans:
                        break
                    rel_failed, step_cmds = snap(), tried
                    rel_queue_all = spans
                    rel_queue = [spans]
                    rel_singles = [[s] for s in reversed(spans)][:RELATIONS_RETRY_SINGLE] \
                        if len(spans) > 1 else []
                elif not failed:
                    if rel_current is rel_queue_all and rel_singles:
                        rel_good = (snap(), rel_current)        # all out matches: now which one
                        rel_queue = list(rel_singles)
                        rel_singles = []
                    else:
                        rel_winner = rel_current
                        break
                if not rel_queue:
                    if rel_good:
                        mark, checked_now = restore(rel_good[0])
                        rel_winner = rel_good[1]
                    else:
                        mark, checked_now = restore(rel_failed)
                        rec["relations_retry"] = "did not help"
                    break
                rel_current = rel_queue.pop(0)
                ctx["rel_retries"] = ctx.get("rel_retries", 0) + 1
                mark, checked_now = restore(pre)
                del cmds[mark:]
                new, pos = _strip_relations(cmds, rel_current, mark)
                cmds[:] = new + list(step_cmds)
                cmd_end[:] = [e - sum(1 for p in pos if p < e) for e in cmd_end]
                mark -= len(pos)
                for k in ("reason", "lockstep"):
                    rec.pop(k, None)
                rec["status"] = "translated"
                checked_now = False
                continue
            fb_next += 1
            if fb_next == 1:
                rec["fallback_because"] = (rec.get("reason") or (rec.get("lockstep") or {}).get("why")
                                           or "the bodies differ from Fusion's")
                if not isinstance(rec["fallback_because"], str):
                    rec["fallback_because"] = json.dumps(rec["fallback_because"])[:300]
            if len(alts) > 1:
                rec["fallback_used"] = fb_next
            rec["fallbacks_used"] = fb_next   # (occurrence_place counts on it)
            del cmds[mark:]
            cmds.extend(alt)
            ctx["sc_tl_len"], ctx["built"], ctx["names"], ctx["groups"] = saved
            for k in ("reason", "lockstep"):
                rec.pop(k, None)
            rec["status"] = "translated"
            checked_now = False
        if rec.get("occurrence_place") and rec.get("fallbacks_used", 0) >= \
                rec.get("occurrence_place_ways", 99):
            rec["occurrence_place"] = "not used: " + rec["occurrence_place"]
        if rel_winner:
            # the step matches with these sketches' relations left out: they stay out
            gone = {id(x) for x in rel_winner}
            ctx["rel_spans"] = [x for x in ctx.get("rel_spans") or [] if id(x) not in gone]
            names_out = [x["sketch"] for x in rel_winner]
            rec["relations_left_out"] = names_out
            for r in steps:
                if r.get("name") in names_out and "relations" in r:
                    r["relations_removed"] = r.pop("relations")
                    r["relations_removed_for_step"] = rec.get("index")
        if cli and (rec.get("status") in ("untranslated", "build-failed", "error")
                    or (rec.get("lockstep") and not rec["lockstep"]["ok"])):
            undone = None
            if len(alts) > 1 and rec.get("lockstep") and not rec["lockstep"]["ok"]:
                # 16 Dec: several ways were tried and the last one built something else. Its
                # bodies were paired after it was built, so the bodies the frozen state replaces
                # were not all found (one stayed twice). The state takes over from the bodies as
                # they stood before the step, as after a step that did not build.
                undone = (ctx.get("sc_tl_len", 0), ctx.get("built"), ctx.get("names"), ctx.get("groups"))
                ctx["sc_tl_len"], ctx["built"], ctx["names"], ctx["groups"] = saved
            if use_frozen_state(step, cmds, mark, ctx, cli, rec):
                checked_now = True
                _note_features(step, None, ctx)
            elif undone:
                ctx["sc_tl_len"], ctx["built"], ctx["names"], ctx["groups"] = undone
        if isinstance(step.get("bodies_after"), list):
            ctx["fusion_bodies"] = _without_lost([b for b in step["bodies_after"] if b.get("solid") is not False])
            if not checked_now and ctx.get("built") is not None:
                # No build at this step, but Fusion may have renamed a body or moved it into
                # a component: pair the names again against what stands in the rebuild.
                ctx["names"], _, ctx["groups"] = match_bodies(ctx["fusion_bodies"], ctx["built"])
        steps.append(rec)
        cmd_end.append(len(cmds))

    # 22 Dec: bodies Fusion's state files brought in open, closed where SolidCraft can sew them
    # (see repair_open_bodies); at the end, so every step and its check stay as they were
    repaired = None
    if cli and ctx.get("built") and marker is None:
        repaired = repair_open_bodies(cli, cmds, ctx.get("fusion_bodies") or [], ctx["built"])
        if repaired and repaired[0]:
            cmds[:] = repaired[0]
            ctx["built"] = repaired[1]
            ctx["names"], _, ctx["groups"] = match_bodies(ctx.get("fusion_bodies") or [], ctx["built"])
    finish = finish_structure(cmds, ctx, cli) if cli and ctx.get("built") else {}

    # Crosslink 2026-11-30: a design saved with its timeline marker rolled back is, in Fusion,
    # the state at the marker; the steps after it wait in the timeline. Roll the rebuild's
    # marker to the same place, or its result holds what those steps make and Fusion does not.
    rolled = None
    if marker is not None:
        kept, source = marker
        rolled = {"fusion_steps_kept": kept, "fusion_steps": len(steps), "source": source}
        if cli:
            res, err = (_cli_json(cli, ["eval"], cmds[:cmd_end[kept - 1]]) if kept
                        else ({"timeline": []}, None))
            if not err and isinstance(res, dict):
                n = len(res.get("timeline") or [])
                cmds.append({"command": "timeline.roll_to", "params": {"position": n}})
                rolled["features_kept"] = n
            else:
                rolled["error"] = (err or "no output")[:200]

    done = sum(1 for s in steps if s["status"] in ("translated", "carried"))
    frozen = sum(1 for s in steps if s["status"] == "frozen")
    checked = [s["lockstep"]["ok"] for s in steps if s.get("lockstep")]
    report = {
        "lockstep_steps": len(checked),
        "lockstep_ok": sum(1 for v in checked if v),
        "first_divergence": next((s["name"] for s in steps
                                  if s.get("lockstep") and not s["lockstep"]["ok"]), None),
        "bodies_lost_on_import": len(import_lost.get(threading.get_ident()) or []),
        "design": doc.get("name"),
        "path": doc.get("path"),
        "units": doc.get("units"),
        "parameters": len(doc.get("parameters", [])),
        "steps_total": len(steps),
        "steps_translated": done,
        "steps_frozen": frozen,
        # translated and switched off, as Fusion has them (counted among the translated)
        "steps_switched_off": sum(1 for s in steps if s.get("switched_off")),
        "coverage": round(done / len(steps), 4) if steps else 0.0,
        "commands": len(cmds),
        "substituted_model_params": substituted,
        "structure": finish,
        "marker_rolled_back": rolled,
        "parameters_refused": dropped_params,
        "dimension_names_refused": dims_refused,
        # Fusion's manifest volume is of the visible bodies; the rebuild holds the hidden ones
        # too. With hidden bodies the last body comparison is the judge, not the volume.
        "fusion_hidden_bodies": sum(1 for b in ctx.get("fusion_bodies") or [] if b.get("visible") is False),
        # The last step's bodies are the design's final state only with the marker at the end.
        "final_bodies_match": bool(ctx.get("built") is not None and ctx.get("fusion_bodies")
                                   and not (rolled and "features_kept" not in rolled)
                                   and match_bodies(ctx["fusion_bodies"], ctx["built"],
                                                    closed=True)[1]),
        "body_names_shared_across_components": shared_names,
        # bodies that came in open, closed by body.repair at the end (repair_open_bodies)
        "open_bodies_repaired": repaired[2] if repaired else None,
        "steps_placed_in_occurrence": sum(1 for s in steps if s.get("occurrence_place")
                                          and not s["occurrence_place"].startswith("not used")),
        "steps": steps,
    }
    return {"commands": cmds}, report


# ---------------------------------------------------------------------------
# sketches on faces
# ---------------------------------------------------------------------------
# Crosslink 2026-11-18: a sketch drawn on a face came across as a plane fixed in space (its
# frame), so the model was right but did not behave like Fusion's: make the coin thicker and
# the logo stays behind inside it. SolidCraft can attach a sketch to a face
# (`sketch.create {plane: {face: point}}`); the attached sketch then has the face's own axes,
# and `plane.anchor.x_axis` / `plane.anchor.coordinates` turn and move it back to the frame the
# sketch was drawn in. Done as a pass over the finished script: each sketch with a frame is
# tried, and the script is only kept when it builds the same bodies as before.
FACE_ATTACH = True
FACE_ATTACH_BUDGET_S = 150
FACE_ATTACH_MAX = 30
FACE_ATTACH_OPEN_BUDGET_S = 3600   # the same pass in one open design (_attach_in_session)
FACE_ATTACH_RESTARTS = 4


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _body_sig(cli, cmds):
    d, err = _cli_json(cli, ["eval"], cmds)
    if err or not isinstance(d, dict):
        return None
    return _sig_of(d.get("bodies"))


def _sig_of(bodies):
    sig = []
    for b in bodies or []:
        bb = b.get("bbox") or {}
        sig.append((b.get("name"), b.get("volume_mm3") or 0.0, b.get("area_mm2") or 0.0,
                    list(bb.get("min") or []) + list(bb.get("max") or [])))
    return sorted(sig, key=lambda t: (str(t[0]), t[1]))


def _same_sig(a, b):
    if a is None or b is None or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x[0] != y[0] or len(x[3]) != len(y[3]):
            return False
        for u, v in ((x[1], y[1]), (x[2], y[2])):
            if abs(u - v) > max(1e-4, 1e-6 * abs(u)):
                return False
        if any(abs(u - v) > 1e-4 for u, v in zip(x[3], y[3])):
            return False
    return True


def _sketch_points(cmds, i, frame, limit=3):
    """World points of what is drawn in the sketch made by command i (first few)."""
    pts = []
    for c in cmds[i + 1:]:
        if not c["command"].startswith("sketch.") or c["command"] == "sketch.create":
            break
        p = c.get("params") or {}
        for q in [p.get("center")] + list((p.get("points") or [])[:1]) + [p.get("start")]:
            if isinstance(q, (list, tuple)) and len(q) >= 2 and all(isinstance(v, (int, float)) for v in q[:2]):
                pts.append([frame["origin"][k] + q[0] * frame["x_dir"][k] + q[1] * frame["y_dir"][k]
                            for k in range(3)])
        if len(pts) >= limit:
            break
    return pts[:limit]


def _place_on_face(s, create, near, nth=0):
    """In the open design `s`: the two commands that draw this sketch on the face of a body lying
    in its plane, with its own frame kept, applied. -> (commands, None), or (None, why not) with
    nothing applied. The nearest face, or from the second nearest on (`nth` 1)."""
    fr = create["params"]["plane"]
    xf, yf, of = fr["x_dir"], fr["y_dir"], fr.get("origin") or [0.0, 0.0, 0.0]
    nf = _cross(xf, yf)
    got, err = s.ex("inspect.measure", {"names_only": True})
    if err:
        return None, err[:200]
    near = near or [list(of)]
    mid = [sum(q[k] for q in near) / len(near) for k in range(3)]
    faces = []
    for name in [b["name"] for b in got.get("bodies") or []][:40]:
        rb, err = s.ex("model.faces", {"body": name})
        if err:
            return None, err[:200]
        for f in rb.get("faces") or []:
            n, q = f.get("plane_normal"), f.get("point")
            if not n or not q or _dot(n, nf) < 0.999999 or \
                    abs(_dot([q[k] - of[k] for k in range(3)], nf)) > 1e-5:
                continue
            c = f.get("centroid") or q
            faces.append((sum((c[k] - mid[k]) ** 2 for k in range(3)), rb.get("body"), f))
    if not faces:
        return None, "no face in the sketch's plane"
    faces.sort(key=lambda t: t[0])
    k, reason = len(s.applied), None
    for _d, body, f in faces[nth:2]:
        on = {"command": "sketch.create", "params": {
            "plane": {"face": f["point"], "body": body, "index": f["index"]}, "project_edges": False}}
        err = s.apply(on)
        if err:
            reason = re.sub(r"step \d+ ", "", err)[:200]
            continue
        reply = s.reply if isinstance(s.reply, dict) else {}
        # by name: after an undo SolidCraft gives the next feature a new number, so the numbers of
        # an open design are not those of the script built from nothing; its names are
        sid = reply.get("name")
        if [n for _i, n in s.fps[-1][0]].count(sid) != 1:
            reason = "no name of its own"
        elif reply.get("attachment") != "exact_face" or sid is None:
            reason = "attachment: {}".format(reply.get("attachment"))
        else:
            res, err = s.ex("timeline.inspect", {"feature": sid})
            try:
                pl = res["definition"]["plane"]["plane"]
                xa, ya, oa = pl["x_dir"], pl["y_dir"], pl["origin"]
            except (KeyError, TypeError):
                reason = "no plane in the reply"
            else:
                na = _cross(xa, ya)
                d = [of[j] - oa[j] for j in range(3)]
                if _dot(nf, na) < 0.999999 or abs(_dot(d, na)) > 1e-6:
                    reason = "other side of the face" if _dot(nf, na) < 0 else "not this plane"
                else:
                    edit = {"command": "timeline.edit", "params": {"feature": sid, "set": {
                        "plane.anchor.x_axis": [round(_dot(xf, xa), 12), round(_dot(xf, ya), 12)],
                        "plane.anchor.coordinates": [round(_dot(d, xa), 9), round(_dot(d, ya), 9)]}}}
                    err = s.apply(edit)
                    if not err:
                        return [on, edit], None
                    reason = re.sub(r"step \d+ ", "", err)[:200]
        if not s.back_to(k):
            raise RuntimeError("a sketch tried on a face could not be taken back")
    return None, reason


def _attach_in_session(cmds, cli, cand, stats):
    """The pass of attach_faces in one open design. 1 Jan: one script after the other, each sketch
    took up to eight builds of the whole design, and a design whose build takes more than 25 s was
    left out altogether: a third of those with sketches on faces, and which ones hung on how busy
    the machine was. Here the design is built twice where every sketch can sit on its face, however
    many there are; only those that change the bodies cost more.

    First as it is, measured at every mark: before the first command after each sketch that
    replaces or removes bodies, and at the end. Then again with every sketch on its face, measured
    at the same marks. Where the bodies differ at a mark, the sketches since the mark before it
    are put on their faces one at a time and those that change the bodies keep their plane; where
    it is a sketch from further back, the design is built again with those the section uses one at
    a time, and then without the ones at fault.
    -> the commands, or None when the open design could not do it (the caller goes the old way)"""
    t0 = time.time()
    why, differs = {}, "bodies differ with it"     # sketch -> why it keeps its plane
    at = {i: next((k for k in range(i + 1, len(cmds))
                   if cmds[k]["command"] in ("file.insert_step", "solid.remove")), len(cmds)) for i in cand}
    marks = sorted(set(at.values()) | {len(cmds)})
    solid_from = next(i for i, c in enumerate(cmds) if not c["command"].startswith("sketch."))
    end_session()      # the step checks are over; two open designs would hold the memory twice
    s = Session(cli)
    try:
        want = {}
        for m in marks:
            bodies, _tl, err = s.build(cmds[:m])
            if err:
                return None
            want[m] = _sig_of(bodies)
        end = want[len(cmds)]
        plain = set()          # sketches that keep their plane
        second = set()         # sketches that do not belong on the nearest face
        known = set()          # sketches found good on their face before the design was built again

        def write(a, b, only=None):
            """Commands a to b of the script, sketches on faces. -> (commands, {sketch: name}, ok)"""
            made, on = [], {}
            for i in range(a, b):
                got = None
                if i in at and i > solid_from and i not in plain and (only is None or i in only):
                    got, no = _place_on_face(s, cmds[i],
                                             _sketch_points(cmds, i, cmds[i]["params"]["plane"], 8),
                                             1 if i in second else 0)
                    if no:
                        why[i] = no
                    if got:
                        on[i] = s.fps[-1][0][-1][1]
                if not got:
                    if s.apply(cmds[i]):
                        return made, on, False
                    got = [cmds[i]]
                made.extend(got)
            return made, on, True

        def late():
            return time.time() - t0 > FACE_ATTACH_OPEN_BUDGET_S

        def afresh():
            _r, err = s.call("new_design", {})
            if err:
                raise RuntimeError("new_design: " + err)
            s.fresh()

        def holds(upto, only):
            """Built again up to a mark with these sketches on faces: the bodies of every mark?"""
            afresh()
            so_far, a = [], 0
            for m in marks[:marks.index(upto) + 1]:
                made, _on, ok = write(a, m, only)
                so_far, a = so_far + made, m
                if not ok:
                    return False
                bodies, _tl, err = s.build(so_far)
                if err or not _same_sig(want[m], _sig_of(bodies)):
                    return False
            return True

        for _try in range(FACE_ATTACH_RESTARTS + 1):
            afresh()
            new, held, a, again = [], {}, 0, False
            for m in marks:
                if late() and not stats.get("out_of_time"):
                    # no more tries: what is known to be good stays, the rest keeps its plane
                    stats["out_of_time"] = True
                    for i in set(at) - known - plain:
                        why.setdefault(i, "no time left")
                    plain.update(set(at) - known)

                def same(made):
                    bodies, _tl, err = s.build(new + made)
                    return not err and _same_sig(want[m], _sig_of(bodies))

                def back():
                    if s.build(new)[2]:
                        raise RuntimeError("the script so far no longer builds")
                made, on, ok = write(a, m)
                if not (ok and same(made)):
                    up = stats.get("out_of_time")
                    # each of the section's sketches, also those after a command that was refused
                    keep = {}
                    mine = [i for i in range(a, m) if i in at and i > solid_from and i not in plain]
                    alone = list(on) if ok and len(on) == 1 else []      # just tried
                    for i in ([] if up else mine):
                        # (also one that found no face: a sketch before it may have been at fault)
                        if late():
                            why.update((k, "no time left") for k in mine[mine.index(i):])
                            break           # (the sketches not tried keep their plane)
                        why.pop(i, None)
                        for nth in ((1,) if i in alone or i in second else (0, 1)):
                            if nth:
                                second.add(i)
                            back()
                            made, on1, ok = write(a, m, set(keep) | {i})
                            if i not in on1:
                                if nth:
                                    why[i] = differs      # the nearest face was one, and no other is
                                break
                            if ok and same(made):
                                keep = on1
                                break
                            why[i] = differs
                    plain.update(i for i in mine if i not in keep)
                    back()
                    made, on, ok = write(a, m, set(keep))
                    if not (ok and same(made)):
                        # not one of these: a sketch from before the last mark, used here
                        text = json.dumps(cmds[a:m])
                        far = [i for i, n in held.items() if json.dumps(n) in text] or list(held)
                        if not far:
                            return None
                        for i in ([] if up else mine):     # tried on top of it: once more without
                            plain.discard(i)
                            why.pop(i, None)
                        good = set(held) - set(far)
                        for i in (sorted(far) if len(far) > 1 else []):
                            if not late() and holds(m, good | {i}):
                                good.add(i)
                        why.update((i, differs) for i in set(far) - good)
                        plain.update(set(far) - good)
                        known = (known | good) - plain
                        again = True
                        break
                new = new + made
                held.update(on)
                a = m
            if not again:
                break
        else:
            return None
    finally:
        s.close()
    stats["tried"] = sum(1 for i in cand if i > solid_from)
    stats["why_not"] = collections.Counter(why[i] for i in why if i not in held)
    if not held:
        return cmds
    # the open design only speeds this up: the script must build the same bodies from nothing
    if not _same_sig(end, _body_sig(cli, new)):
        return None
    stats["attached"] = len(held)
    return new


def attach_faces(cmds, cli):
    """-> (commands, {"tried", "attached", ...}). The commands are the input when nothing held."""
    if not USE_SESSION:
        return _attach_by_scripts(cmds, cli)
    cand = [i for i, c in enumerate(cmds)
            if c["command"] == "sketch.create" and isinstance((c.get("params") or {}).get("plane"), dict)
            and "x_dir" in c["params"]["plane"] and "face" not in c["params"]["plane"]
            and len(c["params"]) == 1]
    if not cand or not any(not c["command"].startswith("sketch.") for c in cmds[:cand[-1]]):
        return cmds, {"tried": 0, "attached": 0}
    key = BUILD_CACHE.key("attach", cli, cmds) if BUILD_CACHE is not None else None
    got = BUILD_CACHE.get(key) if key else None
    if got is not None:
        return got["cmds"], got["stats"]
    stats, failed = {"tried": 0, "attached": 0}, "the bodies differ or a command is refused"
    try:
        new = _attach_in_session(cmds, cli, cand, stats)
    except Exception as e:
        new, failed = None, "{}: {}".format(type(e).__name__, e)[:200]
    if new is None:
        new, stats = _attach_by_scripts(cmds, cli)
        stats["in_session"] = failed
    elif key and not stats.get("out_of_time"):
        BUILD_CACHE.put(key, {"cmds": new, "stats": stats})
    return new, stats


def _attach_by_scripts(cmds, cli):
    """attach_faces without an open design: every look and every check is a script of its own."""
    stats = {"tried": 0, "attached": 0}
    cand = [i for i, c in enumerate(cmds)
            if c["command"] == "sketch.create" and isinstance((c.get("params") or {}).get("plane"), dict)
            and "x_dir" in c["params"]["plane"] and "face" not in c["params"]["plane"]
            and len(c["params"]) == 1]
    if not cand or not any(not c["command"].startswith("sketch.") for c in cmds[:cand[-1]]):
        return cmds, stats
    if len(cand) > FACE_ATTACH_MAX:
        stats["skipped"] = "{} sketches".format(len(cand))
        return cmds, stats
    t0 = time.time()
    before = _body_sig(cli, cmds)
    if before is None:
        return cmds, stats
    if time.time() - t0 > FACE_ATTACH_BUDGET_S / 6.0:
        stats["skipped"] = "build takes {:.0f} s".format(time.time() - t0)
        return cmds, stats
    new = [dict(c) for c in cmds]
    why = collections.Counter()
    stats["why_not"] = why
    shift = 0
    done = []
    for i0 in cand:
        i = i0 + shift
        if time.time() - t0 > FACE_ATTACH_BUDGET_S:
            stats["out_of_time"] = True
            break
        if not any(not c["command"].startswith("sketch.") for c in new[:i]):
            continue                      # nothing built yet: there is no face to sit on
        fr = new[i]["params"]["plane"]
        xf, yf, of = fr["x_dir"], fr["y_dir"], fr.get("origin") or [0.0, 0.0, 0.0]
        nf = _cross(xf, yf)
        stats["tried"] += 1
        # which faces lie in the sketch's plane and look the same way: ask for the bodies there
        # are at this point of the script, then for their faces
        res, err = _cli_json(cli, ["run", "--results"],
                             new[:i] + [{"command": "inspect.measure", "params": {"names_only": True}}])
        try:
            bodies = [b["name"] for b in res[-1]["bodies"]][:40]
        except Exception:
            why[re.sub(r"step \d+ ", "", str(err or "no body list"))[:200]] += 1
            continue
        if not bodies:
            continue
        res, err = _cli_json(cli, ["run", "--results"], new[:i] + [
            {"command": "model.faces", "params": {"body": b}} for b in bodies])
        if err or not isinstance(res, list):
            why[re.sub(r"step \d+ ", "", str(err or "no face list"))[:200]] += 1
            continue
        near = _sketch_points(new, i, fr, 8) or [list(of)]
        mid = [sum(q[k] for q in near) / len(near) for k in range(3)]
        faces = []
        for rb in res[-len(bodies):]:
            for f in (rb or {}).get("faces") or []:
                n, q = f.get("plane_normal"), f.get("point")
                if not n or not q or _dot(n, nf) < 0.999999:
                    continue
                if abs(_dot([q[k] - of[k] for k in range(3)], nf)) > 1e-5:
                    continue
                c = f.get("centroid") or q
                faces.append((sum((c[k] - mid[k]) ** 2 for k in range(3)), rb.get("body"), f))
        if not faces:
            why["no face in the sketch's plane"] += 1
            continue
        faces.sort(key=lambda t: t[0])
        for _d, body, f in faces[:2]:
            probe = new[:i] + [{"command": "sketch.create",
                                "params": {"plane": {"face": f["point"], "body": body, "index": f["index"]},
                                           "project_edges": False}}]
            res1, err = _cli_json(cli, ["run", "--results"], probe)
            if err or not isinstance(res1, list) or not isinstance(res1[-1], dict):
                why[re.sub(r"step \d+ ", "", str(err or "no reply"))[:200]] += 1
                continue
            if res1[-1].get("attachment") != "exact_face" or res1[-1].get("sketch") is None:
                why["attachment: {}".format(res1[-1].get("attachment"))] += 1
                continue
            sid = res1[-1]["sketch"]
            res2, err = _cli_json(cli, ["run", "--results"],
                                  probe + [{"command": "timeline.inspect", "params": {"feature": sid}}])
            if err or not isinstance(res2, list):
                why[re.sub(r"step \d+ ", "", str(err or "no reply"))[:200]] += 1
                continue
            try:
                pl = res2[-1]["definition"]["plane"]["plane"]
                xa, ya, oa = pl["x_dir"], pl["y_dir"], pl["origin"]
            except Exception:
                why["no plane in the reply"] += 1
                continue
            na = _cross(xa, ya)
            d = [of[k] - oa[k] for k in range(3)]
            if _dot(nf, na) < 0.999999 or abs(_dot(d, na)) > 1e-6:
                why["other side of the face" if _dot(nf, na) < 0 else "not this plane"] += 1
                continue
            edit = {"command": "timeline.edit", "params": {"feature": sid, "set": {
                "plane.anchor.x_axis": [round(_dot(xf, xa), 12), round(_dot(xf, ya), 12)],
                "plane.anchor.coordinates": [round(_dot(d, xa), 9), round(_dot(d, ya), 9)]}}}
            trial = new[:i] + [probe[-1], edit] + new[i + 1:]
            # each attachment on its own must leave the bodies as they were (one that does not
            # used to take all the others of the design down with it)
            if not _same_sig(before, _body_sig(cli, trial)):
                why["bodies differ with it"] += 1
                continue
            # 16 Dec: and not only at the end. A frozen step later on puts Fusion's own bodies
            # in, and the end then looks the same whatever the steps in between built: one
            # sketch sat 2.4 % of a body off on its face, its cut removed nothing, and the steps
            # up to the frozen one were reported as checked. So the bodies must also be the same
            # just before the first command after the sketch that replaces or removes bodies.
            m = next((k for k in range(i + 1, len(new))
                      if new[k]["command"] in ("file.insert_step", "solid.remove")), None)
            if m is not None and not _same_sig(_body_sig(cli, new[:m]), _body_sig(cli, trial[:m + 1])):
                why["bodies differ with it before a frozen step"] += 1
                continue
            new = trial
            shift += 1
            done.append(i)
            break
    if not done:
        return cmds, stats
    if _same_sig(before, _body_sig(cli, new)):
        stats["attached"] = len(done)
        return new, stats
    # the bodies differ with the attachments in: keep the script as it was
    stats["reverted"] = len(done)
    return cmds, stats


def verify(cli, script_path):
    """Build the translated script and report what SolidCraft actually made of it."""
    # The CLI runs from its own directory, so the script must be addressed absolutely.
    script_path = os.path.abspath(script_path)
    try:
        p = cli_run([cli, "eval", script_path], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=VERIFY_TIMEOUT_S, cwd=os.path.dirname(cli) or None)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    txt = (p.stdout or "").strip()
    if not txt.startswith("{"):
        return {"ok": False, "error": cli_error(p.stderr or p.stdout)[0][:300]}
    d = json.loads(txt)
    t = d.get("total") or {}
    meshes = [b for b in d.get("bodies") or [] if b.get("measured_by") == "mesh"]
    if meshes:
        # Fusion's volume is of its solid bodies; leave inserted meshes out of the comparison.
        solid = [b for b in d.get("bodies") or [] if b.get("measured_by") != "mesh"]
        t = {"volume_mm3": sum(b.get("volume_mm3") or 0.0 for b in solid),
             "area_mm2": sum(b.get("area_mm2") or 0.0 for b in solid),
             "faces": sum(b.get("faces") or 0 for b in solid)}
        d = dict(d, body_count=len(solid))
    # Getting measurements back at all means every command ran: a failing step makes the CLI
    # report the error instead. Zero bodies is a legitimate result -- plenty of real designs are
    # sketch-only references with no solid in them -- so it is reported, not treated as failure.
    return {"ok": True, "bodies": d.get("body_count") or 0, "meshes": len(meshes),
            "solids": bool(d.get("body_count")),
            "volume_mm3": t.get("volume_mm3"), "area_mm2": t.get("area_mm2"),
            "faces": t.get("faces")}


def fusion_volumes(export_dir):
    """Fusion's own volume per design, from the export manifest.

    Building without error only proves a script ran; it says nothing about whether the result is
    the part you started with. A rebuilt timeline and the STEP export of the same design should
    agree on how much material there is, and that is the only check here that can actually catch
    a translation that is quietly wrong -- a missed cut, a fillet on the wrong edge, an extrude
    that went the other way.
    """
    manifest = os.path.join(export_dir, "manifest.json")
    if not os.path.exists(manifest):
        return {}
    out = {}
    try:
        with open(manifest, encoding="utf-8") as fh:
            for r in json.load(fh).get("designs", []):
                m = r.get("measure") or {}
                if m.get("volume_mm3") and r.get("step"):
                    stem = os.path.splitext(r["step"].replace("\\", "/"))[0]
                    out[stem.lower()] = m["volume_mm3"]
    except Exception:
        return {}
    return out


# Volume on curved faces is measured from a tessellation; a plain cylinder reads 1.1e-4 under
# analytic, so this sits above that floor and far below anything a real mistranslation costs.
REBUILD_TOL = 1e-3

# Most steps per design the next extraction is asked to write a state for.
STATE_WANTED_CAP = 150


def compare_to_fusion(report, rel_stem, volumes):
    """Judge a rebuilt design against Fusion's measurement of the original."""
    _judge(report, rel_stem, volumes)
    if report.get("bodies_lost_on_import") and report.get("fidelity") in ("exact", "exact-with-frozen-steps"):
        # 3 Dec: the rebuild lacks bodies SolidCraft could not import from a frozen state, so it
        # is not the design as Fusion has it, even when everything else pairs up
        report["fidelity"] = "partial-but-matching"
        report["fidelity_capped"] = "{} body(ies) lost on import".format(report["bodies_lost_on_import"])


def _judge(report, rel_stem, volumes):
    want =report.get("fusion_final_volume_mm3") or volumes.get(rel_stem.lower())
    v = report.get("verify") or {}
    if v.get("error") == "timeout":
        # Crosslink 2026-11-21: a build that ran out of time measured nothing; no grade (an
        # import was judged "volume-mismatch" here, and the retry at the end of a run missed it)
        report.pop("fidelity", None)
        return
    if report.get("import_bodies"):
        # imported with its hidden bodies: Fusion's volume in the manifest is of the visible
        # ones only, so this is judged body by body instead
        im = report.get("import_meshes") or {}
        meshes_ok = (not im or (im["fusion"] == im["inserted"]
                                and (v.get("meshes") or 0) == im["fusion"]))
        report["fidelity"] = ("imported-as-is" if report["import_bodies"]["ok"] and meshes_ok
                              else "volume-mismatch")
        return
    if (v.get("ok") and report.get("fusion_final_bodies") == 0 and report.get("fusion_final_meshes")
            and not v.get("bodies")):
        # Crosslink 2026-11-16: a design with history whose result is meshes only (a mesh
        # inserted as its one step) has no volume to compare; it is judged by its meshes.
        if (v.get("meshes") or 0) == report["fusion_final_meshes"]:
            total = report.get("steps_total") or 0
            report["judged_by"] = "meshes (design has no solid or surface body)"
            if report["coverage"] >= 1.0:
                report["fidelity"] = "exact"
            elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
                report["fidelity"] = "exact-with-frozen-steps"
            else:
                report["fidelity"] = "partial-but-matching"
        else:
            report["fidelity"] = "volume-mismatch"
        return
    if want is None or not v.get("ok"):
        return
    if not v.get("volume_mm3"):
        if v.get("bodies"):
            # bodies stand there but SolidCraft measures no volume for them
            report["fusion_volume_mm3"] = want
            report["fidelity"] = "volume-mismatch"
        return
    got = v["volume_mm3"]
    drift = abs(got - want) / want if want else None
    report["fusion_volume_mm3"] = want
    report["volume_drift"] = drift
    if drift is not None and drift <= REBUILD_TOL:
        # Only a design whose every step translated can be called a faithful rebuild; a partial
        # one matching by luck is still partial. In between (schema 22): every step is either
        # translated or taken from Fusion as a frozen state.
        total = report.get("steps_total") or 0
        if report.get("direct_import"):
            report["fidelity"] = "imported-as-is"
        elif report["coverage"] >= 1.0:
            report["fidelity"] = "exact"
        elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
            report["fidelity"] = "exact-with-frozen-steps"
        else:
            report["fidelity"] = "partial-but-matching"
    elif (report.get("fusion_hidden_bodies") and report.get("final_bodies_match")
          and report.get("lockstep_steps") and report["lockstep_ok"] == report["lockstep_steps"]):
        total = report.get("steps_total") or 0
        report["judged_by"] = "bodies (design has hidden bodies)"
        if report["coverage"] >= 1.0:
            report["fidelity"] = "exact"
        elif total and report["steps_translated"] + (report.get("steps_frozen") or 0) >= total:
            report["fidelity"] = "exact-with-frozen-steps"
        else:
            report["fidelity"] = "partial-but-matching"
    else:
        report["fidelity"] = "volume-mismatch"


# Grades whose .sc is the design as Fusion has it (with history, or as exact geometry).
GOOD_GRADES = ("exact", "exact-with-frozen-steps", "partial-but-matching", "imported-as-is")
GEOMETRY_TOL = 5e-3      # a STEP import measured by the other kernel (see IMPORT_VOLUME_TOL)


def geometry_fallback(timeline_path, out_path, report, cli, export_step=None):
    """Crosslink 2026-11-21: every design gets a SolidCraft file that is right.

    A rebuild that does not match Fusion is still saved as <design>.sc (it may be close, and its
    history is worth looking at), but it is not the design. Next to it goes <design>.geometry.sc:
    Fusion's complete final state (every body, hidden ones too, and the meshes) imported as it is.
    No history, but the exact shape. The report says which file to trust. A design that matches
    gets no such file (an old one is removed)."""
    stem = os.path.splitext(out_path)[0]
    geo_json, geo_sc = stem + ".geometry.json", stem + ".geometry.sc"
    if report.get("direct_import") or report.get("fidelity") in GOOD_GRADES:
        for f in (geo_json, geo_sc):
            if os.path.exists(f):
                os.remove(f)
        report.pop("geometry_sc", None)
        return
    if not cli or not os.path.exists(cli):
        return
    try:
        with open(timeline_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except Exception:
        return
    folder = os.path.dirname(os.path.abspath(timeline_path))
    final = os.path.join(folder, (doc.get("final_state") or {}).get("file") or "")
    if (doc.get("final_state") or {}).get("file") and os.path.exists(final):
        source, whole = "final state", final
    elif export_step and os.path.exists(export_step):
        source, whole = "safety export (visible bodies only)", export_step
    else:
        report["geometry_sc"] = {"error": "no STEP file of the design"}
        return
    cmds = []
    if not (source == "final state" and doc.get("final_bodies") == []):
        cmds.append({"command": "file.insert_step", "params": {"path": whole}})
    if source == "final state":
        for m in doc.get("final_meshes") or []:
            mp = os.path.join(folder, m.get("file") or "")
            if m.get("file") and os.path.exists(mp):
                cmds.append({"command": "file.insert_mesh", "params": {"path": mp}})
    if not cmds:
        return
    want = report.get("fusion_final_volume_mm3") or report.get("fusion_volume_mm3")
    v = None
    if STEP_READER:
        with open(geo_json, "w", encoding="utf-8") as fh:
            json.dump({"commands": _with_reader(cmds, STEP_READER)}, fh, indent=2)
        v = verify(cli, geo_json)
        if not (v.get("ok") and want and v.get("volume_mm3")
                and abs(v["volume_mm3"] - want) / want <= GEOMETRY_TOL):
            v = None          # read again with the default reader
    if v is None:
        with open(geo_json, "w", encoding="utf-8") as fh:
            json.dump({"commands": cmds}, fh, indent=2)
        v = verify(cli, geo_json)
    rec = {"source": source}
    if not v.get("ok"):
        rec["error"] = v.get("error")
    else:
        try:
            cli_run([cli, "run", os.path.abspath(geo_json), "--save", os.path.abspath(geo_sc),
                            "--quiet"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                           cwd=os.path.dirname(cli) or None)
        except Exception as e:
            rec["error"] = "save: {}".format(e)
        want = report.get("fusion_final_volume_mm3") or report.get("fusion_volume_mm3")
        if want and v.get("volume_mm3"):
            rec["volume_drift"] = abs(v["volume_mm3"] - want) / want
            rec["matches"] = rec["volume_drift"] <= GEOMETRY_TOL
        rec["bodies"], rec["meshes"] = v.get("bodies"), v.get("meshes")
    rec["file"] = os.path.basename(geo_sc) if os.path.exists(geo_sc) else None
    report["geometry_sc"] = rec
    with open(stem + ".coverage.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)


def one(path, out_path, cli, do_verify, with_constraints=True, export_step=None):
    """Translate one design, and once more where the finished script does not build from nothing.

    The steps are checked in an open session, which can accept a command that a build from nothing
    refuses. The second time every check from that command on builds from nothing (clean_from), so
    its step takes another way or Fusion's state, like any refused step. If the script still does
    not build, the first result stays."""
    tid = threading.get_ident()
    clean_from.pop(tid, None)
    report = _one(path, out_path, cli, do_verify, with_constraints, export_step)
    error = (report.get("verify") or {}).get("error") or ""
    m = re.match(r"error: step (\d+) \(", error)
    if not m or report.get("direct_import") or not USE_SESSION:
        return report
    coverage = os.path.splitext(out_path)[0] + ".coverage.json"
    first = []
    for f in (out_path, coverage):
        with open(f, "rb") as fh:
            first.append((f, fh.read()))
    clean_from[tid] = int(m.group(1))
    try:
        again = _one(path, out_path, cli, do_verify, with_constraints, export_step)
    finally:
        clean_from.pop(tid, None)
    if (again.get("verify") or {}).get("ok"):
        again["clean_build_refused"] = error
        with open(coverage, "w", encoding="utf-8") as fh:
            json.dump(again, fh, indent=2)
        return again
    for f, data in first:
        with open(f, "wb") as fh:
            fh.write(data)
    return report


def _one(path, out_path, cli, do_verify, with_constraints=True, export_step=None):
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    expand_linked(doc)
    lockstep_snaps.pop(threading.get_ident(), None)
    lockstep_stats.pop(threading.get_ident(), None)
    end_session()
    doc["_dir"] = os.path.dirname(os.path.abspath(path))
    if LIBRARY.get("root"):
        doc["_stem"] = os.path.relpath(os.path.abspath(path), LIBRARY["root"]).replace("\\", "/")[: -len(".timeline.json")]
    script, report = translate(doc, with_constraints,
                               cli if cli and os.path.exists(cli) else None)
    # Crosslink 2026-11-15 (evening): a design without a timeline (direct modelling, or an
    # imported file kept as it came) has no history in Fusion either, and one with mesh
    # features has a timeline Fusion cannot be rolled back through, so none of its steps
    # could be read. The migration of both is the geometry itself, as one Import feature: the
    # complete final state the extractor wrote (schema 22, hidden bodies included), or else
    # the STEP file of the safety export (visible bodies).
    if isinstance(doc.get("final_bodies"), list) and doc["final_bodies"]:
        # Crosslink 2026-11-16: the volume of all bodies at the end of the timeline, hidden ones
        # included (schema 23). The export manifest's volume is of the visible bodies only.
        report["fusion_final_volume_mm3"] = sum(b.get("volume_mm3") or 0.0 for b in doc["final_bodies"])
        report["fusion_final_bodies"] = len(doc["final_bodies"])
    elif isinstance(doc.get("final_bodies"), list):
        report["fusion_final_bodies"] = 0
    if isinstance(doc.get("final_meshes"), list):
        report["fusion_final_meshes"] = len(doc["final_meshes"])
    if doc.get("mesh_base"):
        report["mesh_base"] = doc["mesh_base"]
    final = os.path.join(doc["_dir"], (doc.get("final_state") or {}).get("file") or "")
    whole = final if (doc.get("final_state") or {}).get("file") and os.path.exists(final) else \
        (export_step if export_step and os.path.exists(export_step) else None)
    if whole and (not doc.get("timeline") or doc.get("rollback_skipped")):
        fb = doc.get("final_bodies")
        # Crosslink 2026-11-16: a design of mesh bodies only has a final STEP file without a
        # single solid, which SolidCraft refuses; its migration is the meshes alone.
        mesh_only = whole == final and isinstance(fb, list) and not fb
        cmds = [] if mesh_only else [{"command": "file.insert_step", "params": {"path": whole}}]
        meshes_wanted = 0
        for m in doc.get("final_meshes") or []:
            mp = os.path.join(doc["_dir"], m.get("file") or "")
            if m.get("file") and os.path.exists(mp):
                cmds.append({"command": "file.insert_mesh", "params": {"path": mp}})
                meshes_wanted += 1
        if whole == final and isinstance(doc.get("final_meshes"), list):
            report["import_meshes"] = {"fusion": len(doc["final_meshes"]), "inserted": meshes_wanted}
        script = {"commands": cmds}
        report.update(direct_import=True, commands=len(cmds),
                      import_source="final state" if whole == final else "safety export",
                      no_history_because=doc.get("timeline_error") or doc.get("rollback_skipped")
                      or "empty timeline")
        if not doc.get("timeline"):
            report["coverage"] = 1.0
        if whole == final and isinstance(fb, list) and cli and os.path.exists(cli) and cmds:
            if STEP_READER:
                # the reader's import counts only when it pairs with Fusion's bodies
                fast = _with_reader(cmds, STEP_READER)
                b1, e1 = lockstep(cli, fast)
                if not e1 and match_bodies(fb, b1, closed=True)[1]:
                    cmds[:] = fast
                    report["step_reader"] = STEP_READER
                elif not e1:
                    # 22 Dec: or with the bodies it brings in open sewn closed (repair_open_bodies):
                    # the default reader can measure another body of the same file apart from
                    # Fusion (0.36 % on 9.7 mm3) where this one does not
                    got = repair_open_bodies(cli, fast, fb, b1)
                    if got and got[0] and match_bodies(fb, got[1], closed=True)[1]:
                        cmds[:] = got[0]
                        report["step_reader"] = STEP_READER
                        report["open_bodies_repaired"] = got[2]
            built, err = lockstep(cli, cmds)
            if not err:
                # surface bodies (a sheet of an imported assembly) come through STEP as well,
                # so all of Fusion's bodies are compared here, not only the solids
                names, ok, _g = match_bodies(fb, built, closed=True)
                if not ok:
                    # 22 Dec: bodies the file brings in open, closed where SolidCraft can sew them
                    got = repair_open_bodies(cli, cmds, fb, built)
                    if got:
                        report["open_bodies_repaired"] = got[2]
                        if got[0]:
                            cmds[:], built = got[0], got[1]
                            names, ok, _g = match_bodies(fb, built, closed=True)
                if not ok and export_step and os.path.exists(export_step):
                    got = other_export(cli, cmds, export_step, fb)
                    if got:
                        cmds[:], built, reader = got
                        names, ok, _g = match_bodies(fb, built, closed=True)
                        report["import_source"] = "safety export"
                        report.pop("open_bodies_repaired", None)
                        if reader:
                            report["step_reader"] = reader
                unmeasured = 0
                if not ok:
                    # A surface body SolidCraft imports but cannot measure (no extent, no
                    # volume) has nothing to be paired by; it counts as there when the bodies
                    # left over on both sides are of that kind and equally many.
                    used = {b for pr in names.pairs or [] if pr for b in pr}
                    f_left = [b for k, b in enumerate(fb) if not (names.pairs or [None] * len(fb))[k]]
                    s_left = [b for b in built if b.get("name") not in used]
                    if (f_left and len(f_left) == len(s_left)
                            and all(b.get("solid") is False for b in f_left)
                            and all(not (b.get("bbox") or {}).get("min") for b in s_left)):
                        ok, unmeasured = True, len(f_left)
                if not ok:
                    report["import_why"] = explain_mismatch(fb, built, names, _g)
                report["import_bodies"] = {"fusion": len(fb), "built": len(built),
                                           "matched": names.matched, "ok": ok}
                if unmeasured:
                    report["import_bodies"]["surface_bodies_unmeasured"] = unmeasured

    if (FACE_ATTACH and cli and os.path.exists(cli) and not report.get("direct_import")
            and isinstance(script, dict) and script.get("commands")):
        try:
            script["commands"], fa = attach_faces(script["commands"], cli)
            if fa.get("tried") or fa.get("skipped"):
                report["face_sketches"] = fa
        except Exception as e:
            report["face_sketches"] = {"error": "{}: {}".format(type(e).__name__, e)}

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(script, fh, indent=2)
    with open(os.path.splitext(out_path)[0] + ".coverage.json", "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    # The step-by-step checks are over: free the session's design (gigabytes for a large
    # assembly) before verify and the save load the whole script once more.
    end_session()

    if do_verify:
        report["verify"] = verify(cli, out_path)
        # Crosslink 2026-11-15: keep the design itself, not only the script that makes it, so
        # it can be opened in SolidCraft: <design>.sc next to the script. Partial rebuilds are
        # saved too; the report says which they are.
        sc_path = os.path.splitext(out_path)[0] + ".sc"
        if (report["verify"] or {}).get("bodies") or (report["verify"] or {}).get("meshes"):
            try:
                # Crosslink 2026-11-16: --results instead of --quiet: file.insert_step answers
                # with warnings (a body imported as surfaces, a body left out and why), which
                # are SolidCraft's own reasons for an import that differs from Fusion.
                r = cli_run([cli, "run", os.path.abspath(out_path), "--save", os.path.abspath(sc_path),
                                    "--results"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                                   cwd=os.path.dirname(cli) or None)
                if r.returncode != 0 and not os.path.exists(sc_path):
                    # SolidCraft writes nothing when a feature fails on replay; keep the design
                    # anyway (the bodies are what was measured) and say so in the report.
                    report["sc_replay_errors"] = "\n".join(cli_error(r.stderr))[:800]
                    r = cli_run([cli, "run", os.path.abspath(out_path), "--save",
                                        os.path.abspath(sc_path), "--results", "--allow-errors"],
                                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                                       cwd=os.path.dirname(cli) or None)
                warned = []
                try:
                    results = json.loads(r.stdout)
                except Exception:
                    results = []
                for k, res in enumerate(results if isinstance(results, list) else []):
                    if isinstance(res, dict) and res.get("warnings"):
                        warned.append({"command": k, "file": os.path.basename(res.get("path") or ""),
                                       "count": len(res["warnings"]),
                                       "warnings": [str(w)[:400] for w in res["warnings"][:8]]})
                if warned:
                    report["import_warnings"] = warned
            except Exception:
                pass
            report["sc_file"] = os.path.basename(sc_path) if os.path.exists(sc_path) else None
        elif os.path.exists(sc_path):
            os.remove(sc_path)      # a design file from an earlier run that no longer builds
        with open(os.path.splitext(out_path)[0] + ".coverage.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    if lockstep_stats.get(threading.get_ident()):
        report["checks"] = lockstep_stats.pop(threading.get_ident())
    lockstep_snaps.pop(threading.get_ident(), None)
    end_session()
    return report


def run_fingerprint(args):
    """What every result of a run depends on besides the design's own files."""
    def stamp(path):
        try:
            st = os.stat(path)
            return [int(st.st_mtime), st.st_size]
        except OSError:
            return None
    with open(os.path.abspath(__file__), "rb") as fh:
        translator = hashlib.sha256(fh.read()).hexdigest()
    return {"translator": translator, "cli": stamp(args.cli), "verify": bool(args.verify),
            "constraints": bool(args.constraints), "against": os.path.abspath(args.against)}


def unchanged_results(args, root, files, run_meta):
    """{relative timeline path: last run's result} for designs whose input did not change.

    A design counts as unchanged when the last run's report in args.outdir has it, its script is
    still there, and none of its files (the .timeline.json, every `<design>.*` file next to it:
    state and mesh files, and its export `<against>/<design>.step`) was written after that run
    began. Everything else the result depends on (this file, the engine, the options) must be the
    same too, or nothing is reused. A report from before 27 Nov has no `run` record: then its own
    time stands in for the start, and this file and the engine must be older than it."""
    path = os.path.join(args.outdir, "rebuild-report.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        written = os.path.getmtime(path)
    except (OSError, ValueError):
        return {}
    meta = data.get("run")
    if meta:
        if any(meta.get(k) != v for k, v in run_meta.items()):
            print("the last run in {} used another translator, engine or options: building all"
                  .format(args.outdir), flush=True)
            return {}
        since = meta.get("started") or written
    else:
        newer = [p for p in (os.path.abspath(__file__), args.cli)
                 if os.path.exists(p) and os.path.getmtime(p) > written]
        if newer or not args.verify:
            return {}
        since = written
    old = {r.get("stem"): r for r in data.get("designs") or [] if r.get("stem")}
    out = {}
    for f in files:
        rel = os.path.relpath(f, root).replace("\\", "/")
        stem = rel[: -len(".timeline.json")]
        r = old.get(stem)
        if r is None or not os.path.exists(os.path.join(args.outdir, stem + ".json")):
            continue
        base = f[: -len(".timeline.json")]
        mine = [f] + glob.glob(glob.escape(base) + ".*") + [os.path.join(args.against, stem + ".step")]
        if any(os.path.exists(p) and os.path.getmtime(p) > since for p in mine):
            continue
        out[rel] = r
    return out



def utf8_output():
    """30 Nov (Windows test): with its output redirected to a file, a Windows Python writes in the
    ANSI code page (cp1252), and a design name outside it ends the run with UnicodeEncodeError.
    The output is UTF-8 everywhere else (macOS, a Windows console, the night loop's logs)."""
    for st in (sys.stdout, sys.stderr):
        if (getattr(st, "encoding", "") or "").lower().replace("-", "") != "utf8" and hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")


def main():
    global LOCKSTEP_TIMEOUT_S, VERIFY_TIMEOUT_S, SESSION_MAX_BYTES
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help=".timeline.json file, or a folder with --all")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--all", action="store_true", help="translate every timeline under a folder")
    ap.add_argument("--outdir", default=os.path.join(HOME, "cad", "rebuilt"))
    ap.add_argument("--verify", action="store_true", help="build each script and measure it")
    ap.add_argument("--cli", default=DEFAULT_CLI)
    ap.add_argument("--constraints", dest="constraints", action="store_true", default=True,
                    help="re-apply Fusion's sketch constraints and dimensions (the default): "
                         "each sketch is built alone with them first, and one whose curves "
                         "they move or that SolidCraft refuses is drawn without them")
    ap.add_argument("--no-constraints", dest="constraints", action="store_false",
                    help="draw every sketch without its constraints and dimensions")
    ap.add_argument("--jobs", type=int, default=1,
                    help="designs translated at the same time (with --all)")
    ap.add_argument("--against", default=os.path.join(HOME, "cad", "fusion-export"),
                    help="export tree whose manifest holds Fusion's own volumes")
    ap.add_argument("--verify-timeout", type=int, default=VERIFY_TIMEOUT_S, metavar="SECONDS",
                    help="longest a build check may take, for the final build and for each step "
                         "(default %(default)s). Raise it for big assemblies or a slow machine.")
    ap.add_argument("--session-max-gb", type=float, default=None, metavar="GB",
                    help="restart a step-by-step session whose SolidCraft process holds more than "
                         "this (default: the machine's memory / (2 x (jobs + 1)), 16 GB on 64 GB "
                         "with one job; 0 = no limit). One that grows past twice this while it works is ended.")
    ap.add_argument("--no-retry", action="store_true",
                    help="with --all: do not try designs that timed out again one at a time")
    ap.add_argument("--build-cache", default=os.environ.get("CROSSLINK_BUILD_CACHE"), metavar="FILE",
                    help="keep every build's result in this file and reuse it when the same script, "
                         "files and engine come again (default: $CROSSLINK_BUILD_CACHE, else off)")
    ap.add_argument("--step-reader", default=os.environ.get("CROSSLINK_STEP_READER"), metavar="READER",
                    help="read STEP files with this reader of SolidCraft's (cadmpeg) where the result "
                         "pairs with Fusion's bodies, else with the default reader (default: "
                         "$CROSSLINK_STEP_READER, else the default reader only)")
    ap.add_argument("--full", action="store_true",
                    help="with --all: build every design, also those whose input did not change "
                         "since the last run in --outdir")
    args = ap.parse_args()

    LOCKSTEP_TIMEOUT_S = VERIFY_TIMEOUT_S = max(1, args.verify_timeout)
    global BUILD_CACHE, STEP_READER
    STEP_READER = args.step_reader or None
    if args.build_cache:
        BUILD_CACHE = BuildCache(os.path.expanduser(args.build_cache))
    if args.session_max_gb is not None:
        SESSION_MAX_BYTES = int(args.session_max_gb * 2 ** 30) or None
    else:
        ram = physical_memory()
        SESSION_MAX_BYTES = int(ram / (2 * (max(1, args.jobs) + 1))) if ram else None

    if args.verify and not os.path.exists(args.cli):
        sys.exit("solidcraft-cli not found at {}".format(args.cli))

    if args.all:
        root = os.path.abspath(os.path.expanduser(args.input))
        files = []
        for dp, _d, names in os.walk(root):
            for n in names:
                if n.endswith(".timeline.json"):
                    files.append(os.path.join(dp, n))
        if not files:
            sys.exit(
                "no .timeline.json files under {}\n\n"
                "{}\n"
                "Run the ExtractTimeline script inside Fusion first:\n"
                "  Utilities > ADD-INS > Scripts and Add-Ins > ExtractTimeline > Run\n"
                "It writes one .timeline.json per design to ~/cad/fusion-timeline.".format(
                    root,
                    "That folder does not exist yet." if not os.path.isdir(root)
                    else "That folder exists but is empty.",
                )
            )
        files.sort()

        # Crosslink 20 Dec: a design that links other designs of the library is built after them,
        # so their SolidCraft files are there to be linked (see _linked_insert). A linked design
        # the run would leave out is built too.
        LIBRARY["root"] = root
        LIBRARY["built"].clear()
        library_index(root)
        norm = {os.path.normcase(os.path.abspath(f)): f for f in files}
        deps, todo, added = {}, list(files), []
        while todo:
            f = todo.pop()
            deps[f] = []
            for stem in linked_sources_of(f, root):
                d = os.path.join(root, *(stem + ".timeline.json").split("/"))
                d = norm.setdefault(os.path.normcase(os.path.abspath(d)), d)
                if not os.path.exists(d):
                    continue
                deps[f].append(d)
                if d not in deps and d not in todo and d not in files and d not in added:
                    added.append(d)
                    todo.append(d)
        if added:
            print("{} design(s) linked by others added to the run\n".format(len(added)), flush=True)
            files = sorted(set(files) | set(added))
        level = {}

        def level_of(f, path=()):
            if f not in level:
                level[f] = 0 if f in path else 1 + max([level_of(d, path + (f,)) for d in deps.get(f) or []]
                                                       + [-1])
            return level[f]
        waves = [[f for f in files if level_of(f) == n] for n in range(max(map(level_of, files), default=0) + 1)]

        volumes = fusion_volumes(args.against) if args.verify else {}
        if args.verify:
            print("{} designs have a Fusion volume to check against\n".format(len(volumes))
                  if volumes else
                  "no export manifest at {} -- builds will be checked for success only,\n"
                  "not for correctness. Run ExportAllDesigns in Fusion to enable that.\n"
                  .format(args.against))

        reports = []
        started = time.time()
        # Crosslink 2026-11-27: a design whose input did not change since the last run in this
        # outdir (its .timeline.json, its state and mesh files, its export) builds exactly the same,
        # so its result is taken from that run's report. After a pass that fetched states for 8
        # designs this is minutes instead of hours. --full builds everything.
        run_meta = run_fingerprint(args)
        previous = {} if args.full else unchanged_results(args, root, files, run_meta)
        rel_of = lambda f: os.path.relpath(f, root).replace("\\", "/")
        dropped = True
        while dropped:
            # a design is built again when a design it links is
            dropped = [f for f in files if rel_of(f) in previous and
                       any(rel_of(d) not in previous for d in deps.get(f) or [])]
            for f in dropped:
                previous.pop(rel_of(f))
        if previous:
            print("{} of {} designs unchanged since the last run: taken from its report "
                  "(--full builds them again)\n".format(len(previous), len(files)), flush=True)

        def work(f):
            rel = os.path.relpath(f, root).replace("\\", "/")
            stem = rel[: -len(".timeline.json")]
            out_path = os.path.join(args.outdir, stem + ".json")
            try:
                r = one(f, out_path, args.cli, args.verify, args.constraints,
                        os.path.join(args.against, stem + ".step"))
                # The document's own "path" is its folder, so two designs in one folder share it.
                # Carry the full stem as well, which is what identifies a design everywhere else
                # (the export manifest, the rebuilt scripts, this report).
                r["stem"] = stem
                if args.verify:
                    if volumes:
                        compare_to_fusion(r, stem, volumes)
                    geometry_fallback(f, out_path, r, args.cli, os.path.join(args.against, stem + ".step"))
                    register_built(stem, r, args.outdir)
                print("done {}".format(stem), file=sys.stderr, flush=True)
                return rel, stem, r, None
            except Exception as e:
                return rel, stem, None, e

        # Crosslink: the time goes into the engine's own processes, so threads are enough.
        from concurrent.futures import ThreadPoolExecutor
        def work_or_reuse(f):
            rel = os.path.relpath(f, root).replace("\\", "/")
            if rel in previous:
                if args.verify:
                    register_built(rel[: -len(".timeline.json")], previous[rel], args.outdir)
                return rel, rel[: -len(".timeline.json")], previous[rel], None
            return work(f)

        done = {}
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            for wave in waves:      # the designs others link first (see above)
                for f, res in zip(wave, pool.map(work_or_reuse, wave)):
                    done[f] = res
        results = [done[f] for f in files]

        # Crosslink 2026-11-21: a build that runs out of time under load (several jobs, a busy
        # machine) usually finishes when the design is built alone. Try those designs again one
        # at a time with twice the time, so a full run needs no manual re-runs.
        def timed_out(r):
            return r is not None and ((r.get("verify") or {}).get("error") == "timeout"
                                      or any(s.get("reason") == "timeout" for s in r.get("steps") or []))
        again = [k for k, (rel, _stem, r, _e) in enumerate(results) if timed_out(r) and rel not in previous]
        if again and args.verify and not args.no_retry:
            LOCKSTEP_TIMEOUT_S = VERIFY_TIMEOUT_S = 2 * VERIFY_TIMEOUT_S
            print("{} design(s) ran out of time; trying them again one at a time ({} s per build)"
                  .format(len(again), VERIFY_TIMEOUT_S), file=sys.stderr, flush=True)
            end_session()
            for k in again:
                rel = results[k][0]
                res = work(os.path.join(root, rel))
                if res[2] is not None:
                    res[2]["retried_alone"] = True
                    if timed_out(res[2]):
                        res[2]["retried_alone"] = "timed out again"
                results[k] = res
            end_session()
        for rel, stem, r, err in results:
            if err is not None:
                print("FAIL {} - {}".format(rel, err))
                continue
            if args.verify and volumes:
                compare_to_fusion(r, stem, volumes)
            reports.append(r)
            v = r.get("verify") or {}
            vs = ""
            if args.verify:
                if not v.get("ok"):
                    vs = " | BUILD FAILED"
                elif r.get("fidelity") == "exact":
                    vs = " | MATCHES FUSION"
                elif r.get("fidelity") == "exact-with-frozen-steps":
                    vs = " | MATCHES FUSION ({} steps frozen)".format(r.get("steps_frozen"))
                elif r.get("fidelity") == "imported-as-is":
                    vs = " | no history in Fusion: imported as is, matches"
                elif r.get("fidelity") == "partial-but-matching":
                    vs = " | volume matches (partial)"
                elif r.get("fidelity") == "volume-mismatch":
                    vs = " | VOLUME OFF {:.2%}".format(r.get("volume_drift") or 0)
                else:
                    vs = " | built {} bodies".format(v.get("bodies"))
                if v.get("error") == "timeout":
                    vs = " | TIMED OUT (raise --verify-timeout)"
                if r.get("retried_alone"):
                    vs += " (built alone)" if r["retried_alone"] is True else " (alone too)"
                if rel in previous:
                    vs += " (unchanged)"
            print("{:>5.0%}  {:>3}/{:<3} steps  {}{}".format(
                r["coverage"], r["steps_translated"], r["steps_total"], stem[:48], vs))

        os.makedirs(args.outdir, exist_ok=True)
        with open(os.path.join(args.outdir, "rebuild-report.json"), "w", encoding="utf-8") as fh:
            json.dump({"run": dict(run_meta, started=started, jobs=args.jobs), "designs": reports}, fh, indent=2)

        # Crosslink 2026-11-15 (evening): what to ask Fusion for in the next extraction. Every
        # step that was not translated, did not build or built something else, and from the
        # first such step on every later step too (a step after a wrong one may only look
        # right). The extractor (schema 22) writes the bodies each listed step made or changed
        # as a STEP file; steps that change no body cost it nothing.
        wanted = {}
        for r in reports:
            if r.get("fidelity") in ("exact", "imported-as-is") or r.get("direct_import"):
                continue
            first = next((k for k, s in enumerate(r["steps"])
                          if s["status"] in ("untranslated", "build-failed", "error")
                          or (s.get("lockstep") and not s["lockstep"]["ok"])), None)
            if first is None:
                continue
            idx = [s["index"] for s in r["steps"][first:] if s["status"] != "skipped"
                   and s["index"] is not None]
            if idx:
                wanted[r["stem"]] = idx[:STATE_WANTED_CAP]
        with open(os.path.join(args.outdir, "state-wanted.json"), "w", encoding="utf-8") as fh:
            json.dump(wanted, fh, indent=1, ensure_ascii=False)
        print("\nstates to ask Fusion for: {} steps in {} designs (state-wanted.json)".format(
            sum(len(v) for v in wanted.values()), len(wanted)))

        tot = sum(r["steps_total"] for r in reports)
        got = sum(r["steps_translated"] for r in reports)
        print("\n{} designs, {}/{} timeline steps translated ({:.0%})".format(
            len(reports), got, tot, (got / tot) if tot else 0))

        checked = [r for r in reports if r.get("fidelity")]
        if checked:
            exact = sum(1 for r in checked if r["fidelity"] == "exact")
            print("\nwith frozen steps: {}, without history (imported as is): {}".format(
                sum(1 for r in checked if r["fidelity"] == "exact-with-frozen-steps"),
                sum(1 for r in checked if r["fidelity"] == "imported-as-is")))
            part = sum(1 for r in checked if r["fidelity"] == "partial-but-matching")
            off = sum(1 for r in checked if r["fidelity"] == "volume-mismatch")
            print("\nchecked against Fusion's own volumes: {} faithful, {} matching but "
                  "partial, {} wrong".format(exact, part, off))
            geo = [r for r in reports if (r.get("geometry_sc") or {}).get("file")]
            if geo:
                print("exact geometry saved as <design>.geometry.sc for {} designs that are not right "
                      "with history ({} of them match Fusion's volume)".format(
                          len(geo), sum(1 for r in geo if r["geometry_sc"].get("matches"))))

        alone = [r for r in reports if r.get("retried_alone") and r.get("stem", "") + ".timeline.json" not in previous]
        if alone:
            still = [r for r in alone if r["retried_alone"] is not True]
            print("\n{} design(s) ran out of time with {} jobs and were built again alone{}".format(
                len(alone), args.jobs,
                "; {} timed out again: raise --verify-timeout ({} s now)".format(
                    len(still), VERIFY_TIMEOUT_S) if still else ""))

        missing = {}
        for r in reports:
            for s in r["steps"]:
                if s["status"] != "translated":
                    missing[s["entity"]] = missing.get(s["entity"], 0) + 1
        if missing:
            print("\nmost common untranslated steps:")
            for k, v in sorted(missing.items(), key=lambda kv: -kv[1])[:12]:
                print("  {:<34} {}".format(k, v))
        print("\nreport: {}".format(os.path.join(args.outdir, "rebuild-report.json")))
        return 0

    out_path = args.out or os.path.splitext(os.path.splitext(args.input)[0])[0] + ".json"
    r = one(args.input, out_path, args.cli, args.verify, args.constraints)
    print("{}: {}/{} steps translated ({:.0%}), {} commands".format(
        r["design"], r["steps_translated"], r["steps_total"], r["coverage"], r["commands"]))
    for s in r["steps"]:
        if s["status"] != "translated":
            print("  {} #{} {} - {}".format(s["status"], s["index"], s["entity"],
                                            s.get("reason", "")[:90]))
    if args.verify:
        print("verify:", json.dumps(r.get("verify")))
    print("script: {}".format(out_path))
    return 0


if __name__ == "__main__":
    utf8_output()
    sys.exit(main())
