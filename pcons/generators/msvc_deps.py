# SPDX-License-Identifier: MIT
"""Run a compile that reports its headers MSVC's way, and write a depfile.

``cl.exe /showIncludes`` (and ``clang-cl``) print a line for each header a
compile reads. Ninja keeps them itself (``deps = msvc``); make reads only
depfiles, so the Makefile runs such a compile through this script::

    python -I -S msvc_deps.py DEPFILE TARGET -- COMMAND...

It runs COMMAND, prints its output without those lines, and when the compile
succeeds writes DEPFILE: TARGET depends on every header, and each header has
an empty rule of its own, as ``gcc -MP`` writes, so make carries on when one
is deleted. It exits with COMMAND's status.

The Makefile runs it by path, without importing pcons, to keep each compile's
start fast: it uses only the standard library.
"""

from __future__ import annotations

import os
import subprocess
import sys

#: What cl.exe prints before each header. Pinned, as the ninja generator pins
#: it, so a localized compiler fails to match visibly rather than silently.
PREFIX = "Note: including file:"

# cl.exe prints the source's own name first; ninja leaves it out too.
_SOURCE_SUFFIXES = (b".c", b".cc", b".cxx", b".cpp", b".c++")


def _escape(path: bytes) -> bytes:
    """*path* as a depfile names it: forward slashes, and make's specials
    escaped."""
    path = path.replace(b"\\", b"/").replace(b"$", b"$$")
    return path.replace(b" ", b"\\ ").replace(b"#", b"\\#")


def depfile_text(target: bytes, headers: list[bytes]) -> bytes:
    """The depfile for *target* compiled with *headers*."""
    names = [_escape(h) for h in headers]
    lines = [b" \\\n  ".join([_escape(target) + b":", *names])]
    lines += [name + b":" for name in names]
    return b"\n".join(lines) + b"\n"


def run(depfile: str, target: str, command: list[str]) -> int:
    """Run *command*, passing on its output but the header lines, and write
    *depfile* from those lines if it succeeds. Returns its exit status."""
    prefix = PREFIX.encode()
    headers: dict[bytes, None] = {}
    out = sys.stdout.buffer
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith(prefix):
                headers.setdefault(line[len(prefix) :].strip())
            elif not line.strip().lower().endswith(_SOURCE_SUFFIXES):
                out.write(line)
                out.flush()
    if proc.returncode == 0:
        partial = depfile + ".tmp"
        with open(partial, "wb") as f:
            f.write(depfile_text(target.encode(), [h for h in headers if h]))
        os.replace(partial, depfile)
    return proc.returncode


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: msvc_deps.py DEPFILE TARGET -- COMMAND...", file=sys.stderr)
        return 2
    return run(argv[0], argv[1], argv[3:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
