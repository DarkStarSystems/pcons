# SPDX-License-Identifier: MIT
"""project.Object(): one source compiled to one object file."""

from __future__ import annotations

from pathlib import Path

import pytest

from pcons.core.errors import OutputCollisionError, PconsTypeError
from pcons.core.project import Project
from pcons.core.target import Target


@pytest.fixture
def project(tmp_path: Path) -> Project:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.c").write_text("int a(void) { return 1; }\n")
    (src / "b.cpp").write_text("int b() { return 2; }\n")
    (src / "main.c").write_text("int main(void) { return 0; }\n")
    return Project("p", root_dir=tmp_path)


def _paths(nodes) -> list[str]:
    return [node.path.as_posix() for node in nodes]


def test_an_unnamed_object_goes_in_obj_object(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    obj = project.Object(env, "src/a.c")
    project.resolve()

    assert isinstance(obj, Target)
    assert obj.anonymous
    assert _paths(obj.output_nodes) == ["build/obj.object/src/a.c.o"]
    assert obj.name == "obj.object/src/a.c.o"


def test_a_name_names_the_target_and_its_directory(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    obj = project.Object(env, "src/a.c", name="a")
    project.resolve()

    assert not obj.anonymous
    assert project.get_target("a") is obj
    assert _paths(obj.output_nodes) == ["build/obj.a.object/src/a.c.o"]


@pytest.mark.parametrize(
    ("toolchain", "source", "tool", "suffix"),
    [
        ("gcc_toolchain", "src/a.c", "cc", ".o"),
        ("gcc_toolchain", "src/b.cpp", "cxx", ".o"),
        ("clang_cl_toolchain", "src/a.c", "cc", ".obj"),
        ("clang_cl_toolchain", "src/b.cpp", "cxx", ".obj"),
    ],
)
def test_the_source_suffix_picks_the_compiler(
    project, request, toolchain, source, tool, suffix
):
    env = project.Environment(toolchain=request.getfixturevalue(toolchain))
    obj = project.Object(env, source)
    project.resolve()

    [node] = obj.output_nodes
    assert node.path.name == Path(source).name + suffix
    assert node._build_info["tool"] == tool


def test_a_program_and_a_library_take_it_as_a_source(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    obj = project.Object(env, "src/a.c")
    lib = project.StaticLibrary("lib", env, sources=[obj])
    app = project.Program("app", env, sources=["src/main.c", obj])
    project.resolve()

    [obj_path] = _paths(obj.output_nodes)
    assert obj_path in _paths(lib.output_nodes[0].explicit_deps)
    assert obj_path in _paths(app.output_nodes[0].explicit_deps)


def test_its_own_requirements_apply(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    obj = project.Object(env, "src/a.c")
    obj.private.defines.append("ONLY_HERE")
    project.resolve()

    context = obj.output_nodes[0]._build_info["context"]
    assert "ONLY_HERE" in context.defines


def test_two_compiles_of_one_source_need_a_name(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    project.Object(env, "src/a.c")
    other = project.Object(env, "src/a.c")
    other.private.defines.append("OTHER")
    with pytest.raises(OutputCollisionError, match="different name"):
        project.resolve()


def test_identical_compiles_of_one_source_share_one_object(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    first = project.Object(env, "src/a.c")
    second = project.Object(env, "src/a.c", name="second")
    project.resolve()

    assert first.output_nodes == second.output_nodes
    assert _paths(first.output_nodes) == ["build/obj.object/src/a.c.o"]


def test_a_named_object_compiling_differently_has_its_own(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    first = project.Object(env, "src/a.c")
    second = project.Object(env, "src/a.c", name="second")
    second.private.defines.append("OTHER")
    project.resolve()

    assert _paths(first.output_nodes) == ["build/obj.object/src/a.c.o"]
    assert _paths(second.output_nodes) == ["build/obj.second.object/src/a.c.o"]


def test_several_sources_are_refused(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    with pytest.raises(PconsTypeError, match="ObjectLibrary"):
        project.Object(env, ["src/a.c", "src/b.cpp"])


def test_the_environment_comes_first(project, gcc_toolchain):
    env = project.Environment(toolchain=gcc_toolchain)
    with pytest.raises(PconsTypeError, match=r"Object\(env, source\)"):
        project.Object("src/a.c", env)
