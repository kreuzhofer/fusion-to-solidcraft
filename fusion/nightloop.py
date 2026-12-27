#!/usr/bin/env python3
r"""Crosslink 2026-11-17. Runs the ExtractTimeline pass to the end without anyone at the screen.

Start it in a terminal:   python3 -I nightloop.py        (stop it with Ctrl-C)
On Windows:               py -I nightloop.py
Options:                  --mem-cap GB   Fusion memory at which a round stops and Fusion is restarted
                                         (ExtractTimeline's MEM_CAP_GB, 40 by default; lower it on a
                                         machine with less RAM)
                          --select list  read only the designs in _reextract.txt (a pass of step 5);
                                         default: every design of the inventory (step 3)
                          --jobs N       translator jobs between passes (default 4)
                          --max-passes N extraction passes at most (default 8)
                          --extract-only stop when nothing is left to extract (step 3 only)

By default the loop goes on to the end (steps 3 to 5): when nothing is left to extract it quits
Fusion, runs the translator (timeline_to_solidcraft.py --all --verify into ~/cad/fusion-rebuild)
and next_pass.py, and if the translator asked for states that are not on disk yet, it starts the
next extraction pass with them. It ends when next_pass.py says nothing new is needed, when a pass
asked for exactly the same states as the one before (Fusion could not give them), or after
--max-passes.

Work left is counted from files, the same way ExtractTimeline decides what to read: a design of the
inventory (or of the list) without a .timeline.json yet, a file with states pending, and wanted
states (_state_wanted.json, step 5) that the file does not hold.

One loop at a time: it holds ~/cad/work/_nightloop.lock while it runs (a lock left by a loop that is
gone is taken over). A run over the whole inventory refuses to start without the inventory.

Needs the CrosslinkNightRun add-in in Fusion's AddIns folder (it starts ExtractTimeline when a
request file appears). The loop: start Fusion if it is not running, ask for a run, wait for it to
end; if designs are still open (the script stops itself when Fusion's memory passes its cap),
quit Fusion, start it again, ask again. It ends when nothing is left, when a round made no
progress, or after MAX_ROUNDS. ExtractTimeline only reads designs; nothing is saved in Fusion.

macOS and Windows. On Windows Fusion is started with the FusionLauncher.exe under
%LOCALAPPDATA%\Autodesk\webdeploy\production that has its FusionLauncher.exe.ini beside it, the one
the Start menu uses (set FUSION_LAUNCHER to a path to use another one), and
the process is found by its name, Fusion360.exe (FUSION_PROCESS to change it).
"""
import glob, json, os, subprocess, sys, time

WINDOWS = os.name == "nt"

WORK = os.path.normpath(os.path.expanduser("~/cad/work"))
OUT = os.path.normpath(os.path.expanduser("~/cad/fusion-timeline"))
REQUEST, DONE, ALIVE = (os.path.join(WORK, n) for n in ("_run_request.json", "_run_done.json", "_nightrun_alive.txt"))
WANTED = os.path.join(WORK, "_state_wanted.json")
SELECT_LIST = os.path.join(WORK, "_reextract.txt")
INVENTORY = os.path.normpath(os.path.expanduser("~/cad/fusion-inventory/inventory.json"))
APP = "Autodesk Fusion"                                             # macOS application name
WIN_PROCESS = os.environ.get("FUSION_PROCESS", "Fusion360.exe")     # Windows process name
MAX_ROUNDS = 120         # 26 Nov: big assemblies need about 100 states per round (30 rounds would end a pass of 2,800 states early); the no-progress check ends a stuck loop
HARD_CAP_GB = 70.0        # if the script's own guard (40 GB) should fail: end Fusion from outside
LOG = os.path.join(WORK, "_nightloop.log")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REBUILD = os.path.normpath(os.path.expanduser("~/cad/fusion-rebuild"))
SETTINGS = {}             # passed to ExtractTimeline through the add-in (see --mem-cap)


def say(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run(cmd, **kw):
    # 25 Nov: quitting a Fusion at 43 GB took about 3 minutes; osascript's 60 s timeout raised and
    # ended the loop. A command that runs out of time now just returns; the caller looks again.
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, None, e.stdout or "", e.stderr or "")


def pid():
    if WINDOWS:
        r = run(["tasklist", "/FI", "IMAGENAME eq " + WIN_PROCESS, "/FO", "CSV", "/NH"])
        for line in r.stdout.splitlines():
            cells = [c.strip('"') for c in line.split('","')]
            if len(cells) > 1 and cells[0].lower() == WIN_PROCESS.lower() and cells[1].isdigit():
                return int(cells[1])
        return None
    r = run(["pgrep", "-f", "MacOS/Autodesk Fusion"])
    return int(r.stdout.split()[0]) if r.stdout.split() else None


def _win_mem_gb(p):
    """Private bytes of process p on Windows (what ExtractTimeline's memory guard reads too)."""
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + \
                   [(n, ctypes.c_size_t) for n in (
                       "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                       "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage",
                       "PeakPagefileUsage", "PrivateUsage")]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    h = k32.OpenProcess(0x1000 | 0x0010, False, p)   # query limited information, read memory
    if not h:
        return None
    try:
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        return c.PrivateUsage / 1e9 if k32.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb) else None
    finally:
        k32.CloseHandle(h)


def mem_gb(p):
    try:
        if WINDOWS:
            return _win_mem_gb(p)
        t = run(["top", "-l", "1", "-pid", str(p), "-stats", "mem"], timeout=30).stdout.strip().splitlines()[-1].strip()
        return float(t.rstrip("+-")[:-1]) * {"K": 1e-6, "M": 1e-3, "G": 1.0, "T": 1e3}[t.rstrip("+-")[-1]]
    except Exception:
        return None


def win_launcher():
    exe = os.environ.get("FUSION_LAUNCHER")
    if exe and os.path.exists(exe):
        return exe
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Autodesk", "webdeploy", "production")
    # 30 Nov (Windows test): webdeploy has a FusionLauncher.exe in the version folder too, next to
    # Fusion360.exe and without FusionLauncher.exe.ini; started, it only shows "Configuration file
    # ...FusionLauncher.exe.ini is missing or incomplete". The launcher the Start menu uses sits in
    # its own folder with that .ini (whose `cmd` names the current Fusion360.exe), so only a launcher
    # with its .ini counts, the newest .ini first.
    inis = sorted(glob.glob(os.path.join(base, "*", "FusionLauncher.exe.ini")), key=os.path.getmtime, reverse=True)
    for ini in inis:
        exe = ini[:-len(".ini")]
        if os.path.exists(exe):
            return exe
    hits = sorted(glob.glob(os.path.join(base, "*", WIN_PROCESS)), key=os.path.getmtime, reverse=True)
    return hits[0] if hits else None


def launch():
    if not WINDOWS:
        run(["open", "-a", APP])
        return
    exe = win_launcher()
    if not exe:
        say("Fusion's launcher was not found under %LOCALAPPDATA%\\Autodesk\\webdeploy\\production; "
            "set FUSION_LAUNCHER to its path")
        return
    subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True,
                     creationflags=0x00000008 | 0x00000200)   # detached, own process group


def end(p, force=False):
    if WINDOWS:
        run(["taskkill"] + (["/F"] if force else []) + ["/PID", str(p)])
    else:
        run(["kill", "-KILL" if force else "-TERM", str(p)])


def end_helpers():
    """End Fusion's IPMClient.exe left behind once no Fusion runs (Windows).

    2 Dec: an IPMClient.exe whose Fusion had been ended kept running and grew to 22 GB in RAM
    (91 GB private) overnight, until only 3 GB of 64 were free. It belongs to the Fusion that
    started it, and a new Fusion starts its own. Only called when no Fusion is running."""
    if WINDOWS and pid() is None:
        r = run(["taskkill", "/F", "/IM", "IPMClient.exe"])
        if r.returncode == 0:
            say("ended IPMClient.exe left behind by the last Fusion")


def _json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def scope():
    """The designs this run is about, as paths under OUT without suffix (None: unknown)."""
    if SETTINGS.get("SELECT") == "list":
        try:
            with open(SELECT_LIST, encoding="utf-8") as fh:
                return [ln.strip().replace("\\", "/") for ln in fh if ln.strip()]
        except OSError:
            return []
    inv = _json(INVENTORY, None)
    if not inv:
        return None
    return [r["path"] for r in inv.get("designs", [])
            if r.get("ext") == "f3d" and r.get("path") and r.get("bucket") != "unreadable"]


def open_designs():
    """(designs that still need a visit, states still to write) -- see the top of this file."""
    wanted = _json(WANTED, {})
    keys = scope()
    if keys is None:
        keys = list(wanted)
    else:
        keys = list(dict.fromkeys(keys + [k for k in wanted if SETTINGS.get("SELECT") != "list" or k in keys]))
    left, pending = 0, 0
    for key in keys:
        d = _json(os.path.join(OUT, key + ".timeline.json"), None)
        if d is None:
            left += 1
            pending += len(wanted.get(key) or [])
            continue
        # the same test as ExtractTimeline's states_missing (has_state): wanted steps without a
        # state; a base feature's state is written without the `frozen` flag (26 Nov)
        have = {r.get("index") for r in d.get("timeline") or []
                if isinstance(r.get("state_step"), dict)
                and (r["state_step"].get("frozen") or (r["state_step"].get("file") and not r["state_step"].get("error")))}
        missing = set(int(i) for i in wanted.get(key) or []) - have
        # 30 Nov: before-step inputs left for the next visit count as work too
        if d.get("states_pending") or missing or d.get("inputs_pending"):
            left += 1
            pending += d.get("states_pending") or len(missing) or d.get("inputs_pending")
    return left, pending


def alive():
    try:
        return time.time() - os.path.getmtime(ALIVE) < 30
    except OSError:
        return False


def start_fusion():
    opened = 0
    for _ in range(90):                       # up to 15 minutes for Fusion and the add-in
        p = pid()
        if p is not None and alive():
            return True
        # 18 Nov: a killed Fusion was still listed for a moment, so nothing got started. Look
        # again on every pass and start it whenever no Fusion is there (again after 5 minutes).
        if p is None and time.time() - opened > 300:
            end_helpers()
            say("starting Fusion")
            launch()
            opened = time.time()
        time.sleep(10)
    return False


def quit_fusion():
    p = pid()
    if p is None:
        return
    say("quitting Fusion")
    if WINDOWS:
        end(p)                                # asks the window to close, like the close button
    else:
        run(["osascript", "-e", 'tell application "%s" to quit' % APP], timeout=60)
    for how, wait in ((None, 300), ("term", 60), ("kill", 90)):     # a big Fusion needs minutes to quit
        if how:
            say("Fusion still there, ending it:", how)
            end(p, force=(how == "kill" or WINDOWS))
        for _ in range(wait // 5):
            if pid() is None:
                end_helpers()
                time.sleep(20)                # let the system take the memory back
                return
            time.sleep(5)


def one_round(n):
    for f in (DONE, REQUEST, REQUEST + ".taken"):
        if os.path.exists(f):
            os.remove(f)
    with open(REQUEST + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"id": "nightloop-%d-%s" % (n, time.strftime("%H%M%S")), "settings": SETTINGS}, fh)
    os.replace(REQUEST + ".tmp", REQUEST)
    last = 0
    began = time.time()
    while not os.path.exists(DONE):
        p = pid()
        if p is None:
            say("Fusion is gone in the middle of a round")
            return {"ok": False, "error": "Fusion exited"}
        if time.time() - last > 600:
            last = time.time()
            g = mem_gb(p)
            try:
                sp = os.path.join(OUT, "status.txt")
                if os.path.getmtime(sp) < began:
                    st = "script is reading the hub, no design opened yet"   # old line is from the last run
                else:
                    with open(sp, encoding="utf-8") as fh:
                        st = fh.read().strip().splitlines()[-1]
            except Exception:
                st = "?"
            say("Fusion %s GB |" % (round(g, 1) if g else "?"), st[:110])
            if g and g > HARD_CAP_GB:
                say("over the hard cap of", HARD_CAP_GB, "GB: ending Fusion from outside")
                end(p, force=True)
                time.sleep(30)
                return {"ok": False, "error": "hard memory cap"}
        time.sleep(15)
    with open(DONE, encoding="utf-8") as fh:
        return json.load(fh)


def extract():
    """ExtractTimeline rounds until nothing is left. 0: done, 1: stopped (see the log)."""
    left, pending = open_designs()
    say("start (SELECT %s): %d designs open, about %d states to write" % (SETTINGS["SELECT"], left, pending))
    stuck = 0
    for n in range(1, MAX_ROUNDS + 1):
        if left == 0:
            break
        if not start_fusion():
            say("Fusion or the CrosslinkNightRun add-in did not come up (no fresh %s). Stopping." % ALIVE)
            return 1
        res = one_round(n)
        was, was_left = pending, left
        left, pending = open_designs()
        say("round %d ended: ok=%s mem_stop=%s | %d designs open, about %d states left"
            % (n, res.get("ok"), res.get("mem_stop"), left, pending))
        if res.get("error"):
            say(str(res["error"])[-400:])
        # 21 Nov: a design read for the first time may need no state files at all (mesh bases),
        # so fewer open designs counts as progress too
        stuck = stuck + 1 if pending >= was and left >= was_left else 0
        if stuck >= 2:
            say("two rounds without progress. Stopping; Fusion is left as it is.")
            return 1
        if left:
            quit_fusion()
    if left:
        say("stopped after %d rounds." % MAX_ROUNDS)
        return 1
    say("finished: nothing left to extract.")
    return 0


def step(name, cmd, log):
    """Runs a step of the toolkit outside Fusion, its output into log. Returns (exit code, its lines)."""
    home = os.path.expanduser("~")
    say("%s: %s" % (name, " ".join([os.path.basename(cmd[1])] + [c.replace(home, "~") for c in cmd[2:]])))
    began = time.time()
    with open(log, "w", encoding="utf-8") as fh:
        # 30 Nov (Windows test): a Python whose output goes to a file writes in the ANSI code page
        # there (cp1252), so a design name outside it ended the step with "UnicodeEncodeError:
        # 'charmap' codec can't encode characters". The log is read back as UTF-8: write it so.
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        rc = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT, cwd=REPO, env=env)
    with open(log, encoding="utf-8", errors="replace") as fh:
        tail = [ln.rstrip() for ln in fh if ln.strip()]
    say("%s ended (exit %d, %d min), output in %s" % (name, rc, (time.time() - began) // 60, log))
    return rc, tail


def runtime_args(time_limit, cancel_time, verify_timeout=None, no_retry=False, constraints=False):
    args = []
    if time_limit is not None:
        args += ["--time-limit", str(time_limit)]
    if cancel_time is not None:
        args += ["--cancel-time", str(cancel_time)]
    if verify_timeout is not None:
        args += ["--verify-timeout", str(verify_timeout)]
    if no_retry:
        args.append("--no-retry")
    if constraints:
        args.append("--constraints")
    return args


def translate_and_plan(jobs, n, time_limit=None, cancel_time=None, verify_timeout=300,
                       no_retry=False, constraints=False):
    """Steps 4 and 5. Returns True if next_pass.py wrote new states to fetch."""
    cmd = [sys.executable, os.path.join(REPO, "timeline_to_solidcraft.py"),
           OUT, "--all", "--verify", "--outdir", REBUILD, "--jobs", str(jobs)]
    cmd += runtime_args(time_limit, cancel_time, verify_timeout, no_retry, constraints)
    rc, tail = step("translating", cmd, os.path.join(WORK, "_nightloop-translate-%d.log" % n))
    for ln in tail:
        if "faithful" in ln or "matching" in ln or "translated (" in ln:
            say("  " + ln.strip())
    if rc:
        say("the translator failed: " + (tail[-1] if tail else "no output") + ". Stopping.")
        return None
    cmd = [sys.executable, os.path.join(REPO, "next_pass.py")]
    cmd += runtime_args(time_limit, cancel_time)
    rc, tail = step("next_pass", cmd, os.path.join(WORK, "_nightloop-next-pass-%d.log" % n))
    for ln in tail:
        if ln.startswith(("translator asked", "  already on disk", "next pass:", "nothing new")):
            say("  " + ln.strip())
    if rc:
        say("next_pass.py failed: " + (tail[-1] if tail else "no output") + ". Stopping.")
        return None
    return not any(ln.startswith("nothing new") for ln in tail)


LOCK = os.path.join(WORK, "_nightloop.lock")


def _running(p):
    """True if a process with id p exists."""
    if WINDOWS:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(0x1000, False, p)          # query limited information
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(p, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def take_lock():
    """30 Nov (Windows test): a second loop started by accident would remove and write the same
    request files as the first. -> True if this loop holds the lock (a stale one is taken over)."""
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                with open(LOCK, encoding="utf-8") as fh:
                    other = int(fh.read().split()[0])
            except (OSError, ValueError, IndexError):
                other = None
            if other and other != os.getpid() and _running(other):
                say("another nightloop.py is running (process %d; %s). Stopping." % (other, LOCK))
                return False
            try:
                os.remove(LOCK)                       # left by a loop that is gone
            except OSError:
                pass
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("%d %s\n" % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S")))
        return True
    return False


def drop_lock():
    try:
        with open(LOCK, encoding="utf-8") as fh:      # closed first: Windows keeps an open file
            mine = int(fh.read().split()[0]) == os.getpid()
        if mine:
            os.remove(LOCK)
    except (OSError, ValueError, IndexError):
        pass


def main():
    os.makedirs(WORK, exist_ok=True)
    if not take_lock():
        return 1
    try:
        return loop()
    finally:
        drop_lock()


def loop():
    global HARD_CAP_GB
    import argparse
    ap = argparse.ArgumentParser(description="Runs ExtractTimeline rounds unattended (see the top of this file).")
    ap.add_argument("--mem-cap", type=float, metavar="GB",
                    help="Fusion memory at which a round stops and Fusion is restarted (default 40)")
    ap.add_argument("--select", choices=("all", "list"), default="all",
                    help="list: only the designs in _reextract.txt (a step 5 pass); all: the whole inventory")
    ap.add_argument("--jobs", type=int, default=4, help="translator jobs between passes (default 4)")
    ap.add_argument("--verify-timeout", type=int, default=300, metavar="SECONDS",
                    help="longest each translator build check may take in seconds (default 300)")
    ap.add_argument("--time-limit", "--time-limit-seconds", dest="time_limit_seconds",
                    type=int, default=None, metavar="SECONDS",
                    help="omit designs whose previous runtime exceeds this many seconds; default: unlimited")
    ap.add_argument("--cancel-time", "--cancel-time-seconds", dest="cancel_time_seconds",
                    type=int, default=None, metavar="SECONDS",
                    help="interrupt each translated design after this many seconds; default: unlimited")
    ap.add_argument("--max-passes", type=int, default=8, help="extraction passes at most (default 8)")
    ap.add_argument("--no-retry", action="store_true",
                    help="do not retry timed-out designs alone in the translator")
    ap.add_argument("--constraints", action="store_true",
                    help="pass --constraints to the translator")
    ap.add_argument("--extract-only", action="store_true",
                    help="stop when nothing is left to extract; translate and plan by hand")
    a = ap.parse_args()
    for name in ("time_limit_seconds", "cancel_time_seconds", "verify_timeout"):
        value = getattr(a, name)
        if value is not None and value < 0:
            ap.error("{} must be non-negative".format(name.replace("_", "-")))
    SETTINGS["SELECT"] = a.select
    if a.mem_cap:
        SETTINGS.update(MEM_CAP_GB=a.mem_cap, MEM_START_GB=round(a.mem_cap * 0.8, 1))
        HARD_CAP_GB = max(a.mem_cap * 1.75, a.mem_cap + 4)
        say("memory cap %.1f GB (no new design above %.1f GB, hard cap %.1f GB)"
            % (a.mem_cap, SETTINGS["MEM_START_GB"], HARD_CAP_GB))
    if SETTINGS["SELECT"] == "list" and not scope():
        say("--select list, but %s is missing or empty: run next_pass.py first" % SELECT_LIST)
        return 1
    # 30 Nov (Windows test): this refused only without the inventory *and* without a wanted list,
    # so once next_pass.py had written one, a missing inventory started Fusion anyway. A run over
    # the whole inventory needs the inventory; a list run is checked just above.
    if SETTINGS["SELECT"] == "all" and scope() is None:
        say("no inventory (%s): run InventoryHub first" % INVENTORY)
        return 1
    last_plan = None
    for n in range(1, a.max_passes + 1):
        if extract():
            return 1
        if a.extract_only:
            say("next: translate (timeline_to_solidcraft.py --all --verify), then next_pass.py")
            return 0
        quit_fusion()                            # the translator gets the memory
        more = translate_and_plan(a.jobs, n, a.time_limit_seconds, a.cancel_time_seconds,
                                  a.verify_timeout, a.no_retry, a.constraints)
        if more is None:
            return 1
        if not more:
            say("done: the translator needs nothing more from Fusion. Results in %s" % REBUILD)
            return 0
        plan = _json(WANTED, {})
        if plan == last_plan:
            say("the translator asked for the same states again (Fusion did not give them). Stopping.")
            return 1
        last_plan = plan
        SETTINGS["SELECT"] = "list"              # next pass: only the designs next_pass.py listed
        say("pass %d: fetching the states the translator asked for" % (n + 1))
    say("stopped after %d passes; run it again to go on." % a.max_passes)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("stopped by hand; Fusion is left as it is.")
