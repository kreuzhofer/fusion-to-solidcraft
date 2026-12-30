#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Get the solidcraft-cli that the golden suite is tested with (no install, only Python).

    python3 ci/get_solidcraft.py                          the pinned release (ci/solidcraft.txt)
    python3 ci/get_solidcraft.py --version latest         the newest release
    python3 ci/get_solidcraft.py --version 0.77.0 --pin   write that release into ci/solidcraft.txt

Unpacks into <--dir>/<version> and prints the path of the program as its last line, for
SOLIDCRAFT_CLI. The pinned release is checked against the checksums in ci/solidcraft.txt, any
other one against the SHA256SUMS.txt of its release.
"""
import argparse
import hashlib
import os
import platform
import re
import shutil
import sys
import tarfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIN = os.path.join(HERE, "solidcraft.txt")
RELEASES = "https://github.com/tangency-labs/solidcraft/releases"
PLATFORMS = ("linux-x86_64", "linux-aarch64", "macos-aarch64", "macos-x86_64", "windows-x64", "windows-arm64")


def this_platform():
    arm = platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform.startswith("linux"):
        return "linux-aarch64" if arm else "linux-x86_64"
    if sys.platform == "darwin":
        return "macos-aarch64" if arm else "macos-x86_64"
    if os.name == "nt":
        return "windows-arm64" if arm else "windows-x64"
    sys.exit("no solidcraft-cli download for " + sys.platform)


def fetch(url):
    return urllib.request.urlopen(url, timeout=120)


def latest():
    """The newest release's version: where .../releases/latest leads (pre-releases don't count)."""
    with fetch(RELEASES + "/latest") as r:
        m = re.search(r"/tag/v(\d+\.\d+\.\d+)$", r.geturl())
    if not m:
        sys.exit("could not read the newest version from " + r.geturl())
    return m.group(1)


def sums(lines):
    """{file name: checksum} from 'checksum  name' lines."""
    return {m.group(2): m.group(1) for m in (re.match(r"([0-9a-f]{64}) [ *](\S+)$", ln.strip()) for ln in lines) if m}


def read_pin():
    with open(PIN, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    return next(ln.split()[1] for ln in lines if ln.startswith("version ")), sums(lines)


def release_sums(version):
    with fetch("%s/download/v%s/SHA256SUMS.txt" % (RELEASES, version)) as r:
        return sums(r.read().decode("utf-8").splitlines())


def archive(version, plat):
    return "solidcraft-cli-%s-%s.%s" % (version, plat, "tar.gz" if plat.startswith("linux") else "zip")


def write_pin(version, known):
    names = [archive(version, p) for p in PLATFORMS]
    missing = [n for n in names if n not in known]
    if missing:
        sys.exit("release %s has no checksum for %s" % (version, ", ".join(missing)))
    with open(PIN, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("# The SolidCraft release that CI tests with. "
                 "Written by: python3 ci/get_solidcraft.py --version X.Y.Z --pin\n")
        fh.write("version %s\n" % version)
        fh.writelines("%s  %s\n" % (known[n], n) for n in names)


def find_program(folder):
    exe = "solidcraft-cli.exe" if os.name == "nt" else "solidcraft-cli"
    for root, _dirs, files in os.walk(folder):
        if exe in files:
            return os.path.join(root, exe)
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--version", help="X.Y.Z or latest (default: the pinned release)")
    ap.add_argument("--dir", default=os.path.join(os.path.dirname(HERE), "out", "solidcraft"),
                    help="where to unpack (default: out/solidcraft, which git ignores)")
    ap.add_argument("--pin", action="store_true", help="write the release into ci/solidcraft.txt, download nothing")
    a = ap.parse_args()

    pinned, known = read_pin()
    version = latest() if a.version == "latest" else (a.version or pinned).lstrip("v")
    if version != pinned:
        known = release_sums(version)
    if a.pin:
        write_pin(version, known)
        print("pinned " + version)
        return

    folder = os.path.join(os.path.abspath(a.dir), version)
    program = find_program(folder)
    if not program:
        name = archive(version, this_platform())
        want = known.get(name) or sys.exit("no checksum for " + name)
        os.makedirs(folder, exist_ok=True)
        packed = os.path.join(folder, name)
        digest = hashlib.sha256()
        with fetch("%s/download/v%s/%s" % (RELEASES, version, name)) as r, open(packed, "wb") as fh:
            for block in iter(lambda: r.read(1 << 20), b""):
                digest.update(block)
                fh.write(block)
        if digest.hexdigest() != want:
            os.remove(packed)
            sys.exit("checksum of %s is %s, expected %s" % (name, digest.hexdigest(), want))
        # unpack beside, then move into place: a broken-off run leaves no half program behind
        part = os.path.join(folder, "part")
        shutil.rmtree(part, ignore_errors=True)
        if name.endswith(".zip"):
            with zipfile.ZipFile(packed) as z:
                z.extractall(part)
        else:
            with tarfile.open(packed) as t:
                t.extractall(part)
        os.remove(packed)
        os.replace(part, os.path.join(folder, "cli"))
        program = find_program(folder) or sys.exit("no solidcraft-cli in " + name)
        os.chmod(program, 0o755)           # a zip does not keep the permission to run it
    print(program)


if __name__ == "__main__":
    main()
