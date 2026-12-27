#!/usr/bin/env python3
"""Set up the next extraction pass from what the translator asked for.

After a translator run, `state-wanted.json` (next to `rebuild-report.json`) lists for each design
the steps whose state in Fusion would help: steps the translator could not reproduce. Many of
those states are often on disk already (an earlier pass wrote them, but the translator still could
not pair them), and fetching them again would change nothing. This script:

  1. keeps only the designs with at least one state that is not on disk yet, or with before-step
     inputs left for another visit (`inputs_pending`, ExtractTimeline schema 27),
  2. writes `_state_wanted.json` for those designs: the new steps plus every state already on disk,
  3. writes `_reextract.txt` with the same designs, one hub path per line (ExtractTimeline's
     SELECT = "list"),
  4. keeps the previous two files with a time stamp, and says what the pass will do.

Then run `python3 -I fusion/nightloop.py --select list` (or ExtractTimeline by hand with SELECT = "list")
and translate again. Nothing in Fusion is touched.

    python3 next_pass.py                      # defaults below
    python3 next_pass.py --dry-run            # only say what it would write
"""
import argparse
import json
import os
import shutil
import sys
import time
import unicodedata

HOME = os.path.expanduser("~")


def pending_inputs(timelines, skip):
    """(key, doc) of every timeline with before-step inputs left for another visit."""
    for root, _dirs, files in os.walk(timelines):
        for f in files:
            if not f.endswith(".timeline.json"):
                continue
            path = os.path.join(root, f)
            key = os.path.relpath(path, timelines)[: -len(".timeline.json")].replace(os.sep, "/")
            # macOS may hand back decomposed umlauts; the wanted list's keys are composed
            if unicodedata.normalize("NFC", key) in {unicodedata.normalize("NFC", k) for k in skip}:
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, ValueError):
                continue
            if doc.get("inputs_pending"):
                yield key, doc



def prior_runtime(report):
    rt = (report or {}).get("runtime") or {}
    value = rt.get("design_seconds")
    if not isinstance(value, (int, float)) or value < 0:
        return None
    return {"design_seconds": float(value), "interrupted": bool(rt.get("interrupted"))}


def omit_for_time_limit(report, seconds):
    if seconds is None:
        return False
    prior = prior_runtime(report)
    return prior is not None and prior["design_seconds"] > float(seconds)


def utf8_output():
    """30 Nov (Windows test): with its output redirected to a file, a Windows Python writes in the
    ANSI code page (cp1252), and a design name outside it ended the step with UnicodeEncodeError.
    The output is UTF-8 everywhere else (macOS, a Windows console, the night loop's logs)."""
    for st in (sys.stdout, sys.stderr):
        if (getattr(st, "encoding", "") or "").lower().replace("-", "") != "utf8" and hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--wanted", default=os.path.join(HOME, "cad", "fusion-rebuild", "state-wanted.json"),
                    help="the translator's state-wanted.json")
    ap.add_argument("--timelines", default=os.path.join(HOME, "cad", "fusion-timeline"),
                    help="ExtractTimeline's output folder")
    ap.add_argument("--work", default=os.path.join(HOME, "cad", "work"),
                    help="folder of _state_wanted.json and _reextract.txt")
    ap.add_argument("--per-visit", type=int, default=40,
                    help="ExtractTimeline's STATE_CHUNK, for the estimate only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--time-limit", "--time-limit-seconds", dest="time_limit_seconds",
                    type=int, default=None, metavar="SECONDS",
                    help="exclude designs whose previous runtime exceeds this many seconds")
    ap.add_argument("--cancel-time", "--cancel-time-seconds", dest="cancel_time_seconds",
                    type=int, default=None, metavar="SECONDS",
                    help="accepted for propagation; the translator applies per-design cancellation")
    ap.add_argument("--report", default=None,
                    help="previous rebuild-report.json used for runtime-based selection")
    a = ap.parse_args()
    for name in ("time_limit_seconds", "cancel_time_seconds"):
        value = getattr(a, name)
        if value is not None and value < 0:
            ap.error("{} must be non-negative".format(name.replace("_", "-")))
    report_path = a.report or os.path.join(os.path.dirname(os.path.abspath(a.wanted)), "rebuild-report.json")
    try:
        with open(report_path, encoding="utf-8") as fh:
            previous_data = json.load(fh)
    except (OSError, ValueError):
        previous_data = {}
    previous = {r.get("stem"): r for r in previous_data.get("designs", []) if r.get("stem")}

    with open(a.wanted, encoding="utf-8") as fh:
        asked = json.load(fh)
    plan, already, missing_files = {}, 0, []
    omitted = set()
    for key, steps in sorted(asked.items()):
        tl = os.path.join(a.timelines, key + ".timeline.json")
        try:
            with open(tl, encoding="utf-8") as fh:
                doc = json.load(fh)
        except OSError:
            missing_files.append(key)
            continue
        have = {s.get("index") for s in doc.get("timeline") or [] if s.get("state_step")}
        new = sorted(set(int(i) for i in steps) - have)
        already += len(set(int(i) for i in steps) & have)
        if omit_for_time_limit(previous.get(key), a.time_limit_seconds):
            omitted.add(key)
            continue
        if new or doc.get("inputs_pending"):
            plan[key] = {"new": new, "list": sorted(have | set(int(i) for i in steps)),
                         "inputs": doc.get("inputs_pending") or 0}
    # designs the translator asked nothing of whose inputs are not all read yet
    for key, doc in pending_inputs(a.timelines, set(asked) | set(missing_files) | omitted):
        if omit_for_time_limit(previous.get(key), a.time_limit_seconds):
            omitted.add(key)
            continue
        have = sorted(s.get("index") for s in doc.get("timeline") or [] if s.get("state_step"))
        plan[key] = {"new": [], "list": have, "inputs": doc["inputs_pending"]}

    print("translator asked for {} states in {} designs".format(
        sum(len(v) for v in asked.values()), len(asked)))
    print("  already on disk (would change nothing): {}".format(already))
    if missing_files:
        print("  no timeline found for {} designs, left out: {}".format(len(missing_files), ", ".join(missing_files[:5])))
    if omitted:
        print("  omitted by runtime limit: {} designs".format(len(omitted)))
    if not plan:
        print("nothing new to fetch from Fusion: no further pass needed.")
        return 0
    rounds = max(max(1, -(-len(v["new"]) // a.per_visit)) for v in plan.values())
    print("next pass: {} new states in {} designs (about {} visit(s) of the biggest design)".format(
        sum(len(v["new"]) for v in plan.values()), len(plan), rounds))
    inputs = sum(v["inputs"] for v in plan.values())
    if inputs:
        print("  and before-step inputs still to read for {} steps".format(inputs))
    for key, v in plan.items():
        if v["new"]:
            print("  {:4d} new, from step {:<5d} {}".format(len(v["new"]), v["new"][0], key))
        else:
            print("     inputs for {} steps     {}".format(v["inputs"], key))
    if a.dry_run:
        return 0

    os.makedirs(a.work, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    wanted_path = os.path.join(a.work, "_state_wanted.json")
    list_path = os.path.join(a.work, "_reextract.txt")
    for p in (wanted_path, list_path):
        if os.path.exists(p):
            root, ext = os.path.splitext(p)
            shutil.copy2(p, "{}-before-{}{}".format(root, stamp, ext))
    with open(wanted_path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({k: v["list"] for k, v in plan.items()}, fh, indent=1)
    os.replace(wanted_path + ".tmp", wanted_path)
    with open(list_path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write("\n".join(plan) + "\n")
    os.replace(list_path + ".tmp", list_path)
    print("wrote {} and {} (previous versions kept with -before-{})".format(wanted_path, list_path, stamp))
    print("next: run ExtractTimeline with SELECT = \"list\" (or fusion/nightloop.py), then translate again")
    return 0


if __name__ == "__main__":
    utf8_output()
    sys.exit(main())
