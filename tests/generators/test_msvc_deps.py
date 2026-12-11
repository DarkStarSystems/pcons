# SPDX-License-Identifier: MIT
"""The depfile make reads for a compile that reports headers MSVC's way."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

from pcons.core.project import Project
from pcons.generators import msvc_deps
from pcons.generators.generator import BaseGenerator
from pcons.generators.makefile import MakefileGenerator


def _compiler(script: str) -> list[str]:
    """A stand-in compiler: Python running *script*."""
    return [sys.executable, "-c", textwrap.dedent(script)]


def test_the_depfile_lists_each_header_with_a_rule_of_its_own():
    text = msvc_deps.depfile_text(
        b"obj/a.c.obj", [b"C:\\Program Files\\inc\\a.h", b"D:\\src\\#b$.h"]
    )
    assert text == (
        b"obj/a.c.obj: \\\n"
        b"  C:/Program\\ Files/inc/a.h \\\n"
        b"  D:/src/\\#b$$.h\n"
        b"C:/Program\\ Files/inc/a.h:\n"
        b"D:/src/\\#b$$.h:\n"
    )


def test_a_compile_keeps_its_output_but_the_header_lines(tmp_path, capfd):
    depfile = tmp_path / "a.c.obj.d"
    status = msvc_deps.run(
        str(depfile),
        "a.c.obj",
        _compiler(
            """
            print("a.c")
            print("Note: including file: C:\\\\inc\\\\a.h")
            print("Note: including file:  C:\\\\inc\\\\b.h")
            print("Note: including file: C:\\\\inc\\\\a.h")
            print("a.c(3): warning C4100: unused")
            """
        ),
    )

    assert status == 0
    assert capfd.readouterr().out.splitlines() == ["a.c(3): warning C4100: unused"]
    assert depfile.read_bytes() == msvc_deps.depfile_text(
        b"a.c.obj", [b"C:\\inc\\a.h", b"C:\\inc\\b.h"]
    )


def test_a_failed_compile_leaves_the_depfile_alone(tmp_path):
    depfile = tmp_path / "a.c.obj.d"
    depfile.write_bytes(b"a.c.obj: old.h\n")
    status = msvc_deps.run(
        str(depfile),
        "a.c.obj",
        _compiler(
            """
            import sys
            print("Note: including file: new.h")
            sys.exit(2)
            """
        ),
    )

    assert status == 2
    assert depfile.read_bytes() == b"a.c.obj: old.h\n"


def test_a_command_is_required(capsys):
    assert msvc_deps.main(["a.d", "a.obj"]) == 2
    assert "usage" in capsys.readouterr().err


def test_make_runs_an_msvc_compile_through_it(tmp_path, clang_cl_toolchain):
    (tmp_path / "a.c").write_text("int main(void) { return 0; }\n")
    project = Project("p", root_dir=tmp_path, build_dir=tmp_path / "build")
    env = project.Environment(toolchain=clang_cl_toolchain)
    project.Program("app", env, sources=["a.c"])
    MakefileGenerator().generate(project)
    BaseGenerator._generate_pending(project)

    makefile = (tmp_path / "build" / "Makefile").read_text()
    script = Path(msvc_deps.__file__).as_posix()
    [compile_line] = [line for line in makefile.splitlines() if "/showIncludes" in line]
    assert f"-I -S {script} obj.app/a.c.obj.d obj.app/a.c.obj -- " in compile_line
    assert "-include obj.app/a.c.obj.d" in makefile


def test_a_gcc_compile_writes_its_own(tmp_path, gcc_toolchain):
    (tmp_path / "a.c").write_text("int main(void) { return 0; }\n")
    project = Project("p", root_dir=tmp_path, build_dir=tmp_path / "build")
    env = project.Environment(toolchain=gcc_toolchain)
    project.Program("app", env, sources=["a.c"])
    MakefileGenerator().generate(project)
    BaseGenerator._generate_pending(project)

    assert "msvc_deps" not in (tmp_path / "build" / "Makefile").read_text()
