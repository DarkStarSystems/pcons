# SPDX-License-Identifier: MIT
"""Tests for pcons.generators.makefile."""

import pytest

from pcons.core.builder import CommandBuilder
from pcons.core.errors import PconsError
from pcons.core.node import FileNode
from pcons.core.project import Project
from pcons.core.subst import PathToken
from pcons.core.target import Target
from pcons.generators.generator import BaseGenerator
from pcons.generators.makefile import MakefileGenerator


def normalize_path(p: str) -> str:
    """Normalize path separators for cross-platform comparison."""
    return p.replace("\\", "/")


class TestMakefileGenerator:
    def test_is_generator(self):
        gen = MakefileGenerator()
        assert gen.name == "makefile"

    def test_creates_makefile(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=".")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        makefile = tmp_path / "Makefile"
        assert makefile.exists()

    def test_header_contains_project_name(self, tmp_path):
        project = Project("myproject", root_dir=tmp_path, build_dir=".")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "Makefile").read_text()
        assert "myproject" in content

    def test_writes_builddir_variable(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "out")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "out" / "Makefile").read_text()
        # Build dir should be the absolute path
        assert "BUILDDIR :=" in content

    def test_disables_builtin_rules(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=".")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "Makefile").read_text()
        assert ".SUFFIXES:" in content
        assert "--no-builtin-rules" in content

    def test_writes_phony_targets(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=".")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "Makefile").read_text()
        assert ".PHONY:" in content
        assert "all" in content
        assert "clean" in content

    def test_writes_clean_target(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")
        gen = MakefileGenerator()

        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        assert "clean:" in content
        assert "rm -rf" in content


class TestMakefileBuildStatements:
    def test_writes_build_rule_for_target(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        # Create a target with a node that has build info
        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "app.o")
        source_node = FileNode(tmp_path / "src" / "main.c")

        # Simulate what a builder would do
        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "language": "c",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )

        target.intermediate_nodes.append(output_node)
        target.add_source(source_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        # Build rules are emitted relative to the build dir (make runs
        # there via -C); absolute node paths under the build dir normalize
        # the same way as canonical build/-prefixed ones.
        assert "app.o:" in content
        assert "build/app.o:" not in content
        assert "main.c" in content

    def test_writes_directory_rules(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "obj" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.c")
        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )

        target.intermediate_nodes.append(output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        # Directory rule should exist
        assert "mkdir -p" in content

    def test_order_only_prerequisites(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "obj" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.c")
        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )

        target.intermediate_nodes.append(output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        # Order-only prerequisite syntax: target: prereqs | order-only
        assert " | " in content

    def test_order_only_deps_join_the_order_only_list(self, tmp_path):
        """Make has no `|` implicit kind, so its `|` slot is ninja's `||`."""
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "obj" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.c")
        generated = FileNode(tmp_path / "build" / "gen.c")
        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )
        output_node.order_after(generated)

        target.intermediate_nodes.append(output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        rule = next(ln for ln in content.splitlines() if ln.startswith("obj/main.o:"))
        prereqs, order_only = rule.split(" | ", 1)
        assert "gen.c" not in prereqs
        assert "gen.c" in order_only


class TestMakefileAliases:
    def test_writes_aliases(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=".")

        # Create a simple target
        target = Target("mylib")
        output_node = FileNode(tmp_path / "build" / "libmylib.a")
        target.output_nodes.append(output_node)

        # Create an alias
        project.Alias("all_libs", output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "Makefile").read_text()
        assert "all_libs:" in content

    def test_an_alias_may_contain_another_alias(self, tmp_path):
        """Alias names are declared .PHONY, so one works as a prerequisite
        of another."""
        project = Project("test", root_dir=tmp_path, build_dir=".")
        inner_node = FileNode(tmp_path / "build" / "libmylib.a")
        inner = project.Alias("inner", inner_node)
        project.Alias("outer", inner)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "Makefile").read_text()
        outer_line = next(
            line for line in content.splitlines() if line.startswith("outer:")
        )
        assert "inner" in outer_line.split()


class TestMakefileDefaultTarget:
    def test_writes_default_goal(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app", target_type="program")
        output_node = FileNode(tmp_path / "build" / "app")
        target.output_nodes.append(output_node)
        target._resolved = True

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        assert ".DEFAULT_GOAL" in content


class TestMakefileEscaping:
    def test_escapes_dollar_signs(self, tmp_path):
        gen = MakefileGenerator()
        result = gen._escape_path("path/with$dollar")
        assert result == "path/with$$dollar"

    def test_handles_normal_paths(self, tmp_path):
        gen = MakefileGenerator()
        result = gen._escape_path("/some/normal/path.o")
        assert result == "/some/normal/path.o"


class TestMakefileDepfiles:
    def test_includes_depfiles(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "obj" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.c")
        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "sources": [source_node],
            "depfile": PathToken(suffix=".d"),
            "deps_style": "gcc",
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )

        target.intermediate_nodes.append(output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        assert "-include obj/main.o.d\n" in content

    def test_includes_a_depfile_by_its_own_path(self, tmp_path):
        """A depfile a tool names itself is included as named, whatever its
        name or directory."""
        project = Project("test", root_dir=tmp_path)
        env = project.Environment()
        env.Command(
            target="out.txt",
            source="in.txt",
            command="gen $SOURCE $TARGET",
            depfile="deps/out.dep",
        )

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        assert "-include deps/out.dep\n" in content
        assert "*.d" not in content


class TestMakefileImplicitDeps:
    def test_implicit_deps_added_to_prereqs(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.c")
        header_node = FileNode(tmp_path / "include" / "header.h")

        output_node._build_info = {
            "tool": "cc",
            "command_var": "cmdline",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Object", "cc", "cmdline", src_suffixes=[".c"], target_suffixes=[".o"]
        )
        # Add implicit dependency (e.g., from header scanner)
        output_node.implicit_deps.append(header_node)

        target.intermediate_nodes.append(output_node)

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        # Implicit dep should be in prerequisites
        assert "header.h" in content

    def test_depends_is_a_prereq_but_not_on_the_command_line(
        self, tmp_path, gcc_toolchain
    ):
        """G24, make side: make has no `|`, so an implicit dep is an ordinary
        prerequisite — but it must stay out of the recipe's $in expansion."""
        project = Project("test", root_dir=tmp_path, build_dir="build")
        env = project.Environment(toolchain=gcc_toolchain)
        (tmp_path / "main.c").write_text("int main(void){return 0;}\n")
        gen = env.Command(
            target="build/generated.h",
            source="spec.yml",
            command="python gen.py $SOURCE $TARGET",
        )
        project.Program("app", env, sources=["main.c"], depends=[gen])

        MakefileGenerator().generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        lines = content.splitlines()
        rule = next(i for i, ln in enumerate(lines) if ln.startswith("obj.app/"))
        assert "generated.h" in lines[rule]
        recipe = lines[rule + 1]
        assert recipe.startswith("\t")
        assert "generated.h" not in recipe
        assert "main.c" in recipe


class TestMakefilePostBuild:
    def test_post_build_skips_the_targets_own_object_files(
        self, tmp_path, gcc_toolchain
    ):
        """A post-build step belongs to the linked output, not to every .o.

        A guard written as `node in target.nodes` would match intermediates
        *plus* outputs, landing the step on the compile recipe too (see the
        ninja test of the same name).
        """
        (tmp_path / "a.c").write_text("int a(void){return 1;}\n")
        project = Project("p", root_dir=tmp_path, build_dir="build")
        env = project.Environment(toolchain=gcc_toolchain)
        lib = project.SharedLibrary("mylib", env, sources=["a.c"])
        lib.post_build("echo linked $out")

        MakefileGenerator().generate(project)
        BaseGenerator._generate_pending(project)
        recipes = [
            line
            for line in (tmp_path / "build" / "Makefile").read_text().splitlines()
            if line.startswith("\t")
        ]
        compile_recipes = [r for r in recipes if " -c " in r]
        assert compile_recipes
        assert not any("echo linked" in r for r in compile_recipes)
        assert any("echo linked" in r for r in recipes)

    def test_post_build_commands_appended(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app", target_type="program")
        output_node = FileNode(tmp_path / "build" / "app")
        source_node = FileNode(tmp_path / "build" / "main.o")

        output_node._build_info = {
            "tool": "link",
            "command_var": "linkcmd",
            "sources": [source_node],
        }
        output_node.builder = CommandBuilder(
            "Program", "link", "linkcmd", src_suffixes=[".o"], target_suffixes=[""]
        )

        # Create a mock environment with the link tool
        class MockLinkTool:
            linkcmd = "gcc -o $TARGET $SOURCES"

        class MockEnv:
            link = MockLinkTool()

            def subst(self, template, **kwargs):
                return template

        target._env = MockEnv()
        target.intermediate_nodes.append(output_node)
        target.output_nodes.append(output_node)
        target._builder_data["post_build_commands"] = [
            "chmod +x $out",
            "echo 'Built $out'",
        ]
        project._resolved = True  # Skip auto-resolve since we set up nodes manually

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        # Post-build commands should be chained with &&
        assert "&&" in content
        assert "chmod +x" in content
        assert "echo" in content


class TestMakefileRecipeDollarEscaping:
    def test_rpath_origin_survives_make(self, tmp_path):
        """A literal $ORIGIN rpath flag must be doubled ($$ORIGIN) so Make's
        own $-expansion pass doesn't mangle it before the shell ever runs
        the recipe (Make would otherwise read $O as variable O, an empty
        variable, turning $ORIGIN/../lib into RIGIN/../lib).

        ``build_info["command"]`` here mirrors exactly what the resolver
        stores for a real build (see Resolver._expand_single_node_command):
        a token list where the user's ``$$ORIGIN`` has already been
        collapsed by subst() to a literal single-dollar ``$ORIGIN``,
        protected from the *shell* by quoting but not yet from Make.
        """
        from pcons.core.subst import SourcePath, TargetPath

        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app", target_type="program")
        output_node = FileNode(tmp_path / "build" / "app")
        source_node = FileNode(tmp_path / "build" / "main.o")

        output_node._build_info = {
            "tool": "link",
            "command_var": "linkcmd",
            "sources": [source_node],
            "command": [
                "gcc",
                "-o",
                TargetPath(),
                SourcePath(),
                "-Wl,-rpath,$ORIGIN/../lib",
            ],
        }
        output_node.builder = CommandBuilder(
            "Program", "link", "linkcmd", src_suffixes=[".o"], target_suffixes=[""]
        )

        target.intermediate_nodes.append(output_node)
        target.output_nodes.append(output_node)
        project._resolved = True  # Skip auto-resolve since nodes are hand-built

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        assert "$$ORIGIN/../lib" in content
        # A bare single-dollar $ORIGIN would mean Make's own pass wasn't
        # escaped away; make sure it doesn't appear un-doubled.
        assert "$ORIGIN" not in content.replace("$$ORIGIN", "")


class TestMakefileSrcDir:
    def test_srcdir_replaced_with_project_root(self, tmp_path):
        """$SRCDIR in Command() commands is replaced with project root for make."""
        project = Project("test", root_dir=tmp_path, build_dir="build")
        env = project.Environment()

        env.Command(
            target="output.txt",
            source="input.txt",
            command="python $SRCDIR/scripts/generate.py $SOURCE $TARGET",
        )
        project.resolve()

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = normalize_path((tmp_path / "build" / "Makefile").read_text())
        # $SRCDIR should become the absolute project root path
        project_root = normalize_path(str(tmp_path))
        assert f"{project_root}/scripts/generate.py" in content
        # Original $SRCDIR should not appear
        assert "$SRCDIR" not in content


class TestMakefileTestRecipe:
    def test_test_recipe_quotes_and_escapes_python_exe(
        self, tmp_path, gcc_toolchain, monkeypatch
    ):
        """sys.executable is quoted for the shell and $-escaped for Make, so
        an interpreter path containing a space or $ survives both a shell
        argument split and Make's own $-expansion pass over the recipe.
        """
        import sys

        fake_python = "/opt/my tools/py$thon/bin/python3"
        monkeypatch.setattr(sys, "executable", fake_python)

        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")
        env = project.Environment(toolchain=gcc_toolchain)
        src = tmp_path / "main.c"
        src.write_text("int main(void){return 0;}\n")
        prog = project.Program("prog", env, sources=[str(src)])
        project.Test("prog.smoke", prog)

        project.resolve()

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        # Shell-quoted (single quotes, so the embedded space is part of one
        # argument) and $-escaped ($$ so Make doesn't consume $t as a
        # variable reference before the shell ever sees the line).
        assert "'/opt/my tools/py$$thon/bin/python3'" in content
        assert "test-build" in content


class TestMakefileShellOperators:
    """A recipe has to keep shell syntax as syntax.

    `to_shell_command(shell="bash")` must exempt the operators from quoting: a
    command written `tool $SOURCE > $TARGET` rendered as `tool src '>' out`
    hands the tool ">" and the output path as arguments and redirects nothing.
    """

    def _recipe(self, tmp_path, command: str) -> str:
        project = Project("redirect", root_dir=tmp_path, build_dir="build")
        (tmp_path / "in.txt").write_text("data\n")
        env = project.Environment()
        env.Command(
            target=project.build_dir / "out.txt", source=["in.txt"], command=command
        )

        MakefileGenerator().generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        return next(
            line
            for line in content.splitlines()
            if line.startswith("\t") and "tool" in line
        )

    def test_redirection_survives(self, tmp_path):
        recipe = self._recipe(tmp_path, "tool $SOURCE > $TARGET")

        assert "> out.txt" in recipe
        assert "'>'" not in recipe

    def test_pipeline_survives(self, tmp_path):
        recipe = self._recipe(tmp_path, "tool $SOURCE | filter > $TARGET")

        assert "| filter" in recipe
        assert "'|'" not in recipe


class TestMakefileEmbeddedMarkers:
    """A marker that is part of a larger argument, and $$ for a dollar the
    command wants kept."""

    def _recipe(self, tmp_path, template, contains, sources=("a.txt", "b.txt")):
        project = Project("test", root_dir=tmp_path, build_dir="build")
        env = project.Environment()
        env.Command(target="out.txt", source=list(sources), command=template)
        project.resolve()

        gen = MakefileGenerator()
        gen.generate(project)
        BaseGenerator._generate_pending(project)

        content = (tmp_path / "build" / "Makefile").read_text()
        return next(
            line.strip()
            for line in content.splitlines()
            if line.startswith("\t") and contains in line
        )

    def test_prefix_stays_next_to_the_path(self, tmp_path):
        recipe = self._recipe(tmp_path, "./${SOURCES[0]} $TARGET ${SOURCES[1:]}", "./")

        assert "./" in recipe
        assert "a.txt" in recipe and "b.txt" in recipe

    def test_prefix_repeats_over_a_slice(self, tmp_path):
        recipe = self._recipe(tmp_path, "gen -i${SOURCES[0:]} $TARGET", "gen ")

        assert recipe.count("-i") == 2

    def test_literal_dollar_survives_make_and_the_shell(self, tmp_path):
        """Make's own $-pass needs it doubled; the shell needs it quoted."""
        recipe = self._recipe(tmp_path, "gen --stamp=$$Rev $TARGET", "gen ")

        assert "--stamp=$$Rev" in recipe
        assert "--stamp=$Rev" not in recipe.replace("--stamp=$$Rev", "")


class TestMakefileMatchesNinja:
    """Two generators, one build description: where they can both express
    something they have to express the same thing."""

    def _makefile(self, tmp_path, gcc_toolchain, build):
        project = Project("mk", root_dir=tmp_path, build_dir="build")
        env = project.Environment(toolchain=gcc_toolchain)
        build(project, env)
        MakefileGenerator().generate(project)
        BaseGenerator._generate_pending(project)
        return (tmp_path / "build" / "Makefile").read_text()

    def test_unindexed_target_names_every_output(self, tmp_path, gcc_toolchain):
        """Ninja's $out expands to all of them."""

        def build(project, env):
            (tmp_path / "in.txt").write_text("x\n")
            env.Command(
                target=["a.txt", "b.txt"],
                source=["in.txt"],
                command=["touch", "$TARGETS"],
            )

        content = self._makefile(tmp_path, gcc_toolchain, build)

        assert "touch a.txt b.txt" in content

    def test_embedded_target_does_not_rewrite_bare_multi_output_target(
        self, tmp_path, gcc_toolchain
    ):
        def build(project, env):
            env.Command(
                target=["a.txt", "b.txt"],
                source=[],
                command=["tool", "-o", "$TARGET", "-Map=${TARGET}.map"],
            )

        content = self._makefile(tmp_path, gcc_toolchain, build)
        recipe = next(
            line.strip()
            for line in content.splitlines()
            if line.strip().startswith("tool -o ")
        )
        assert "tool -o a.txt b.txt" in recipe
        assert recipe.count("-Map=") == 2
        assert "-Map=a.txt.map" in recipe
        assert "-Map=b.txt.map" in recipe

    def test_embedded_source_does_not_rewrite_bare_multi_input_source(
        self, tmp_path, gcc_toolchain
    ):
        def build(project, env):
            env.Command(
                target="out.txt",
                source=["a.txt", "b.txt"],
                command=["tool", "-i", "$SOURCE", "--dep=${SOURCE}.d"],
            )

        content = self._makefile(tmp_path, gcc_toolchain, build)
        recipe = next(
            line.strip()
            for line in content.splitlines()
            if line.strip().startswith("tool -i ")
        )
        inputs = recipe.split(" --dep=", 1)[0]
        assert "a.txt" in inputs
        assert "b.txt" in inputs
        assert recipe.count("--dep=") == 2
        assert "a.txt.d" in recipe
        assert "b.txt.d" in recipe

    def test_extra_command_flags_reach_the_recipe(self, tmp_path, gcc_toolchain):
        """They carry an install mode, and gcc's module-mapper path."""

        def build(project, env):
            (tmp_path / "s.sh").write_text("#!/bin/sh\n")
            project.Install("bin", ["s.sh"], mode=0o755)

        content = self._makefile(tmp_path, gcc_toolchain, build)

        assert "--mode 755" in content


class TestPathsWithSpaces:
    """make splits names on whitespace, so a space in a path has to be escaped.

    Unescaped, `obj/src with spaces/x.o` is three names, and make reports "No
    rule to make target `obj/src'" — issue #70.
    """

    def test_a_target_escapes_its_spaces(self) -> None:
        assert MakefileGenerator()._escape_path(
            "obj/src with spaces/my program.c.o"
        ) == ("obj/src\\ with\\ spaces/my\\ program.c.o")

    def test_dollars_are_still_doubled(self) -> None:
        assert MakefileGenerator()._escape_path("obj/a$b.o") == "obj/a$$b.o"

    def test_both_at_once(self) -> None:
        assert MakefileGenerator()._escape_path("a $b/c d.o") == "a\\ $$b/c\\ d.o"

    def test_a_path_without_spaces_is_untouched(self) -> None:
        assert MakefileGenerator()._escape_path("obj/plain.o") == "obj/plain.o"


class TestMakefileDyndep:
    """make cannot express dependencies discovered during the build."""

    def _project_using_dyndep(self, tmp_path):
        project = Project("test", root_dir=tmp_path, build_dir=tmp_path / "build")

        target = Target("app")
        output_node = FileNode(tmp_path / "build" / "obj" / "main.o")
        source_node = FileNode(tmp_path / "src" / "main.cpp")
        output_node._build_info = {
            "tool": "cxx",
            "command_var": "cmdline",
            "sources": [source_node],
            "dyndep": "cxx_modules.dyndep",
        }
        output_node.builder = CommandBuilder(
            "Object", "cxx", "cmdline", src_suffixes=[".cpp"], target_suffixes=[".o"]
        )
        target.intermediate_nodes.append(output_node)
        return project

    def test_dyndep_is_refused(self, tmp_path):
        project = self._project_using_dyndep(tmp_path)

        gen = MakefileGenerator()
        gen.generate(project)

        with pytest.raises(PconsError, match="ninja"):
            BaseGenerator._generate_pending(project)

    def test_nothing_is_written_before_the_refusal(self, tmp_path):
        project = self._project_using_dyndep(tmp_path)

        gen = MakefileGenerator()
        gen.generate(project)

        with pytest.raises(PconsError):
            BaseGenerator._generate_pending(project)
        assert not (tmp_path / "build" / "Makefile").exists()


def _platform(monkeypatch: pytest.MonkeyPatch, os_name: str) -> None:
    from pcons.configure.platform import Platform

    windows = os_name == "windows"
    platform = Platform(
        os=os_name,
        arch="x86_64",
        is_64bit=True,
        exe_suffix=".exe" if windows else "",
        shared_lib_suffix=".dll" if windows else ".so",
        shared_lib_prefix="" if windows else "lib",
        static_lib_suffix=".lib" if windows else ".a",
        static_lib_prefix="" if windows else "lib",
        object_suffix=".obj" if windows else ".o",
    )
    monkeypatch.setattr("pcons.configure.platform.get_platform", lambda: platform)


class TestMakefileOnWindows:
    """A Makefile's recipes run in a POSIX shell, on Windows MSYS2's or
    Git's, whose runtime would rewrite MSVC's /flags as paths."""

    @staticmethod
    def _makefile(tmp_path) -> str:
        project = Project("test", root_dir=tmp_path, build_dir=".")
        MakefileGenerator().generate(project)
        BaseGenerator._generate_pending(project)
        return (tmp_path / "Makefile").read_text()

    def test_msys_path_conversion_is_off(self, tmp_path, monkeypatch):
        _platform(monkeypatch, "windows")
        content = self._makefile(tmp_path)
        assert "export MSYS2_ARG_CONV_EXCL := *" in content
        assert "export MSYS_NO_PATHCONV := 1" in content

    def test_elsewhere_there_is_nothing_to_turn_off(self, tmp_path, monkeypatch):
        _platform(monkeypatch, "linux")
        assert "MSYS" not in self._makefile(tmp_path)

    def test_a_built_tool_is_run_with_a_directory(self, tmp_path, monkeypatch):
        """sh never looks in the working directory for a bare name, and
        would drop the backslash of cmd.exe's .\\tool.exe."""
        _platform(monkeypatch, "windows")
        assert MakefileGenerator._executable_form("tool.exe") == "./tool.exe"
        assert MakefileGenerator._executable_form("bin/tool.exe") == "./bin/tool.exe"
        absolute = (tmp_path / "tool.exe").as_posix()
        assert MakefileGenerator._executable_form(absolute) == absolute
