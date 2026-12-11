# SPDX-License-Identifier: MIT
"""Ninja build file generator.

Generates build.ninja files from a configured pcons Project.

Typically used via the ``Generator()`` factory::

    from pcons import Generator
    Generator().generate(project)  # Ninja is the default

Direct use: ``NinjaGenerator().generate(project)``
"""

from __future__ import annotations

import hashlib
import itertools
import logging
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO, cast

from pcons.configure.platform import get_platform
from pcons.core.debug import trace, trace_value
from pcons.core.errors import PconsValueError
from pcons.core.node import AliasNode, FileNode, Node
from pcons.core.paths import PathResolver
from pcons.core.subst import (
    ColorFlag,
    NodeVar,
    PathToken,
    color_flags_allowed,
    color_flags_forced,
)
from pcons.generators import msvc_deps
from pcons.generators.generator import (
    BaseGenerator,
    apply_context_overrides,
    relativize_path_flag,
)

if TYPE_CHECKING:
    from pcons.core.environment import Environment
    from pcons.core.project import Project
    from pcons.core.subst import CommandToken
    from pcons.core.target import Target

logger = logging.getLogger(__name__)

#: How a build statement names the project top: ninja's own variable.
TOPDIR = "$topdir"

#: The longest flag a warning shows whole.
_SHORT_FLAG = 100


# The header line that records whether a build.ninja carries ColorFlags.
_COLOR_HEADER = "# Colored diagnostics: "


def writes_color_flags(runner: str | None = None) -> bool:
    """Whether build.ninja gets its commands' ColorFlags.

    Only for a runner that strips color escapes from a command's output when
    its own output is not a terminal: ninja does; n2 and samurai pass them
    through. The runner is *runner*, else the one $NINJA names, else ninja.
    Never when NO_COLOR is set, and for any runner when color is forced.
    """
    if color_flags_forced():
        return True
    runner = runner or os.environ.get("NINJA")
    strips = not runner or Path(runner).stem.lower() == "ninja"
    return strips and color_flags_allowed()


def color_flags_written(ninja_file: Path) -> bool | None:
    """Whether *ninja_file* was written with ColorFlags; None if it doesn't say."""
    try:
        with open(ninja_file, encoding="utf-8") as f:
            for line in itertools.islice(f, 8):
                if line.startswith(_COLOR_HEADER):
                    return line[len(_COLOR_HEADER) :].strip() == "on"
    except OSError:
        pass
    return None


class NinjaGenerator(BaseGenerator):
    """Generator that produces Ninja build files.

    Writes a complete build.ninja: variables, deduplicated rules, build
    statements, phony aliases, and default targets.
    """

    _supports_compile_commands = True
    _is_build_generator = True

    # Characters that need escaping in Ninja
    ESCAPE_CHARS = re.compile(r"([$:\s])")

    def __init__(self) -> None:
        super().__init__("ninja")
        self._rules: dict[str, str] = {}  # rule_name -> command
        self._rule_counter = 0
        self._output_dir: Path | None = None  # Set during generate()
        self._project_root: Path | None = None  # Set during generate()
        self._topdir: str = ".."  # Relative path from output_dir to project root
        # Anchors of the project's paths, set during generate()
        self._resolver: PathResolver = PathResolver(Path("."), Path("build"))
        self._build_dir_parts: tuple[str, ...] = ()  # Parts of relative build_dir
        self._warned_absolute_paths: set[str] = set()
        self._warned_build_dir_paths: set[str] = set()
        # id(node) -> (rule_key, command); reset per generate()
        self._rule_key_cache: dict[int, tuple[str, str]] = {}
        # id(target) -> the pool its max_jobs option gave it
        self._pools: dict[int, str] = {}
        # Whether ColorFlag markers are written; set during generate()
        self._color = False

    def _generate_impl(self, project: Project, output_dir: Path) -> None:
        """Generate build.ninja in output_dir."""
        trace("generate", "Generating ninja files to: %s", output_dir)
        trace_value("generate", "targets", len(project.targets))

        output_dir.mkdir(parents=True, exist_ok=True)
        ninja_file = output_dir / "build.ninja"

        # Reset state for this generation
        self._rules = {}
        self._rule_counter = 0
        self._output_dir = output_dir.resolve()
        self._project_root = project.root_dir.resolve()
        self._resolver = PathResolver(self._project_root, Path(project._build_dir))
        self._build_dir_parts = Path(project._build_dir).parts
        self._warned_absolute_paths = set()
        self._warned_build_dir_paths = set()
        self._rule_key_cache = {}
        self._topdir = self._resolver.path_text(self._project_root, built=False)
        self._color = writes_color_flags()

        with open(ninja_file, "w", encoding="utf-8") as f:
            self._write_header(f, project)
            self._write_variables(f, project)
            self._write_rules(f, project)
            self._write_pools(f, project)
            self._write_builds(f, project)
            self._write_regen(f, project, ninja_file)
            self._write_aliases(f, project)
            self._write_tests(f, project)
            self._write_defaults(f, project)

    def _write_header(self, f: TextIO, project: Project) -> None:
        """Write file header comment."""
        f.write(f"# Generated by pcons for project: {project.name}\n")
        f.write("# Do not edit - regenerate with 'pcons generate'\n")
        f.write(f"{_COLOR_HEADER}{'on' if self._color else 'off'}\n")
        # Scanner scopes split discovered deps across per-target dyndep
        # files; a file may then require a path another file declares as an
        # implicit output, which ninja resolves reliably from 1.11 on.
        version = "1.11" if getattr(project, "_scan_scopes", None) else "1.10"
        f.write(f"ninja_required_version = {version}\n")
        f.write("\n")

    def _write_variables(self, f: TextIO, project: Project) -> None:
        """Write global variables."""
        f.write("# Global variables\n")
        # builddir is "." since the ninja file is in the build directory
        f.write("builddir = .\n")
        # topdir: relative path from build dir to project root
        f.write(f"topdir = {self._escape_path(self._topdir)}\n")
        f.write("\n")

    def _write_rules(self, f: TextIO, project: Project) -> None:
        """Write rule definitions (identical commands share a rule)."""
        f.write("# Rules\n")

        for target in project.targets:
            env = target._env
            for node in self._get_target_build_nodes(target):
                self._ensure_rule(f, node, target, env)

        # Also check nodes tracked in environments
        for env in project.environments:
            for node in getattr(env, "_created_nodes", []):
                if isinstance(node, FileNode) and (
                    node.builder is not None
                    or getattr(node, "_build_info", None) is not None
                ):
                    self._ensure_rule(f, node, None, env)

        f.write("\n")

    def _find_env_for_node(
        self, node: FileNode, project: Project
    ) -> Environment | None:
        """Find the environment that created a node."""
        for env in project.environments:
            if node in getattr(env, "_created_nodes", []):
                return env
        return None

    def _resolve_rule_key(
        self,
        node: FileNode,
        build_info: dict[str, Any],
        target: Target | None,
        env: Environment | None,
    ) -> tuple[str, str]:
        """Resolve the rule key and expanded command for a build node.

        Single source of truth for rule naming: both _ensure_rule() and
        _write_build_statement() use it, so the answer is memoized per node —
        the work (relativizing every token, quoting, wrapping, hashing) is the
        generator's dominant cost, and computing it twice also leaves room for
        the two answers to disagree.
        """
        cached = self._rule_key_cache.get(id(node))
        if cached is not None:
            return cached
        result = self._compute_rule_key(node, build_info, target, env)
        self._rule_key_cache[id(node)] = result
        return result

    def _compute_rule_key(
        self,
        node: FileNode,
        build_info: dict[str, Any],
        target: Target | None,
        env: Environment | None,
    ) -> tuple[str, str]:
        """The uncached body of :meth:`_resolve_rule_key`."""
        from pcons.core.subst import to_shell_command

        tool_name = build_info.get("tool", "unknown")
        command_var = build_info.get("command_var", "cmdline")
        custom_rule_name = build_info.get("rule_name")

        # Resolve the command string
        command_raw = build_info.get("command")
        extra_command_flags = build_info.get("extra_command_flags") or []
        cwd = cast("Path | None", build_info.get("cwd"))

        launcher = cast("list[str]", build_info.get("launcher") or [])

        if command_raw is None:
            command = self._expand_command_fallback(node, build_info, env)
        elif isinstance(command_raw, list):
            command_tokens = list(command_raw)
            for flag in extra_command_flags:
                if flag not in command_tokens:
                    command_tokens.append(flag)
            all_targets = build_info.get("all_targets") or []
            # $out holds the explicit outputs only; an implicit one (a Swift
            # module, an MSVC export file) is written after "|" and is not a
            # path that attached text or a slice should reach.
            explicit_outputs = [
                info
                for info in (build_info.get("outputs") or {}).values()
                if isinstance(info, dict) and not info.get("implicit", False)
            ]
            relativized_tokens = self._relativize_command_tokens(
                cast(list[str], command_tokens),
                path_flags=self._path_flags(env, tool_name),
                source_count=len(build_info.get("sources") or []),
                target_count=len(all_targets) or len(explicit_outputs) or 1,
                cwd=cwd,
                edge=self._edge_label(node, target),
            )
            # Launcher tokens are a program and its arguments, not paths in the
            # graph, so they are passed through as written rather than
            # rewritten for the execution directory. Quoting still applies.
            # A template may name a per-edge variable this edge never set
            # (a link's LINK_ARCHIVES, say); ninja expands it empty, so it is
            # a ninja variable here too, not text to escape.
            named = {t.name for t in command_tokens if isinstance(t, NodeVar)}
            command = to_shell_command(
                [*launcher, *relativized_tokens],
                shell="ninja",
                extra_ninja_vars=frozenset(
                    {*cast(dict, build_info.get("vars") or {}), *named}
                ),
            )
        else:
            command = command_raw
            for flag in extra_command_flags:
                if f" {flag}" not in command:
                    command = f"{command} {flag}"
            if launcher:
                command = f"{to_shell_command(launcher, shell='ninja')} {command}"

        if cwd is not None:
            command = self._run_in_dir(command, cwd)

        # Wrap with the target's pre/post-build commands
        pre_build_prefix = self._get_pre_build_prefix(node, target)
        if pre_build_prefix:
            command = pre_build_prefix + command.lstrip()
        post_build_suffix = self._get_post_build_suffix(node, target)
        if post_build_suffix:
            command = command.rstrip() + post_build_suffix

        command = self._route_through_shell(command)

        # Compute rule key
        if custom_rule_name:
            rule_key = custom_rule_name
        else:
            # Rule behavior is affected not only by command text but also by
            # dependency parsing mode/restat. If we dedupe solely by command,
            # a module object (no depfile/deps) can accidentally share a rule
            # with a regular C++ object (gcc depfile), dropping headers tracking.
            depfile = build_info.get("depfile")
            deps_style = build_info.get("deps_style")
            restat = bool(build_info.get("restat"))

            dep_sig = "none"
            if deps_style == "msvc":
                dep_sig = "msvc"
            elif deps_style == "gcc":
                if isinstance(depfile, PathToken):
                    dep_sig = f"gcc:{depfile.suffix}"
                else:
                    dep_sig = "gcc"

            # The description is part of the rule, so two edges may only
            # share one if theirs agree.
            description = build_info.get("description") or ""
            hash_body = (
                f"{command}\n{dep_sig}\nrestat:{int(restat)}\ndesc:{description}"
            )
            cmd_hash = hashlib.md5(hash_body.encode()).hexdigest()[:8]
            rule_key = f"{tool_name}_{command_var}_{cmd_hash}"

        return rule_key, command

    def _ensure_rule(
        self,
        f: TextIO,
        node: FileNode,
        target: Target | None,
        env: Environment | None = None,
    ) -> str:
        """Ensure a rule exists for this node's builder, return rule name.

        Uses the resolver's pre-expanded command from _build_info["command"];
        nodes without one fall back to _expand_command_fallback().
        """
        build_info = getattr(node, "_build_info", None)
        if build_info is None:
            return "phony"

        if "primary_node" in build_info:
            # A secondary output of a multi-output edge: the primary node's
            # build statement lists it, so it needs no rule of its own.
            return "phony"

        tool_name = build_info.get("tool", "unknown")
        custom_rule_name = build_info.get("rule_name")

        rule_key, command = self._resolve_rule_key(node, build_info, target, env)

        if rule_key not in self._rules:
            rule_name = rule_key
            description = f"{tool_name.upper()} $out"

            # Use description from build_info if provided
            custom_description = build_info.get("description")
            if custom_description:
                description = str(custom_description)
            elif custom_rule_name:
                description = "COMMAND $out"

            # Write the rule
            f.write(f"rule {rule_name}\n")
            f.write(f"  command = {command}\n")
            f.write(f"  description = {description}\n")

            # Add depfile support based on builder configuration
            depfile = build_info.get("depfile")
            deps_style = build_info.get("deps_style")

            if deps_style == "msvc":
                f.write("  deps = msvc\n")
                # Ninja's default msvc_deps_prefix is the English
                # "Note: including file: " that cl.exe emits. On a
                # localized (e.g. German/Japanese) cl.exe this default
                # silently matches nothing and header deps are dropped, so
                # pin it explicitly rather than relying on ninja's default.
                f.write(f"  msvc_deps_prefix = {msvc_deps.PREFIX} \n")
            elif deps_style == "gcc":
                # A depfile named after the output is the rule's; one with a
                # path of its own is bound on the edge.
                if isinstance(depfile, PathToken) and depfile.suffix:
                    f.write(f"  depfile = $out{depfile.suffix}\n")
                f.write("  deps = gcc\n")

            if build_info.get("restat"):
                f.write("  restat = 1\n")

            f.write("\n")
            self._rules[rule_key] = rule_name

        return self._rules[rule_key]

    # Shell operators that only mean anything to a shell. A command using one
    # has to be routed through one on Windows (see _route_through_shell).
    _SHELL_OPERATORS = (
        " && ",
        " || ",
        " | ",
        " > ",
        " >> ",
        " < ",
        # Stderr redirects are shell syntax too, and " > " is not a substring
        # of " 2> " -- without these a command whose only operator is one of
        # them goes to CreateProcess with the redirect as a literal argument.
        " 2> ",
        " 2>> ",
        " 2>&1 ",
        " >&2 ",
    )

    def _route_through_shell(self, command: str) -> str:
        """Run *command* through cmd.exe when it needs a shell, on Windows.

        Ninja hands a command to CreateProcess directly on Windows — there is
        no shell — so ``a && b`` reaches ``a`` as the literal arguments "&&"
        and "b", and silently does half the work. (On Unix ninja always uses
        /bin/sh, so nothing is needed there.) ``/s`` makes cmd strip exactly
        the outer quotes and leave the rest alone, so quoted arguments inside
        the command survive.
        """
        if not get_platform().is_windows:
            return command
        if not any(op in command for op in self._SHELL_OPERATORS):
            return command
        if command.startswith(("cmd ", "cmd.exe ")):
            return command  # already explicit about wanting a shell
        return f'cmd.exe /s /c "{command}"'

    def _run_in_dir(self, command: str, cwd: Path) -> str:
        """Wrap *command* so it runs in *cwd*, and come back afterwards.

        Ninja runs every edge from the build directory, and everything else on
        the command line counts on that: the pre/post-build commands wrapped
        around this one (``write_if_different``'s stash, say) name their files
        relative to it. So the ``cd`` is paired with a ``cd`` back rather than
        left to leak into the rest of the ``&&`` chain — a one-way ``cd`` is
        exactly the trap this argument exists to remove.

        Both directions are written relative to the build dir where possible,
        so build.ninja stays relocatable; only a directory no relative path
        can reach (another Windows drive) falls back to absolute.
        """
        cd = "cd /d" if get_platform().is_windows else "cd"
        there = self._dir_argument(cwd, base=self._output_dir)
        back = self._dir_argument(self._output_dir, base=cwd)
        return f"{cd} {there} && {command} && {cd} {back}"

    #: A directory a shell needs no help reading.
    _PLAIN_DIR = re.compile(r"^[\w./\\:-]+$")

    def _dir_argument(self, directory: Path | None, *, base: Path | None) -> str:
        """*directory* as a ``cd`` argument, seen from *base*.

        Quoted for the shell ninja will use — cmd.exe doesn't honour single
        quotes, /bin/sh keeps expanding inside double ones — and $-escaped for
        ninja itself.
        """
        rel = str(directory)
        if directory is not None and base is not None:
            try:
                rel = os.path.relpath(directory, base)
            except ValueError:
                rel = str(directory)  # different Windows drive
        windows = get_platform().is_windows
        # cmd.exe reads a leading "/" as a switch, so give it backslashes.
        rel = rel.replace("\\", "/").replace("/", "\\" if windows else "/")
        quote = '"' if windows else "'"
        escaped = rel.replace("$", "$$")
        if self._PLAIN_DIR.match(rel):
            return escaped
        return f"{quote}{escaped}{quote}"

    def _extra_build_commands(
        self,
        node: FileNode,
        target: Target | None,
        key: str,
    ) -> list[str]:
        """The target's pre/post-build commands, if *node* is an output node.

        These are baked into the rule command, so targets with different
        pre/post-build commands get different rules (via the command hash).
        $out and $in are left as literals for ninja to expand at build time:
        ninja runs from the build directory, so they are already
        build-dir-relative, matching the paths in the main command.

        The test is ``output_nodes`` alone: ``Target.nodes`` also holds the
        intermediates, so testing it would put a post-build step meant for a
        linked library onto every object file the target compiles. An
        ObjectLibrary's objects *are* its outputs, so they still qualify.
        """
        if target is None or node not in target.output_nodes:
            return []

        builder_data = getattr(target, "_builder_data", {}) or {}
        return list(builder_data.get(key, []))

    def _get_post_build_suffix(
        self,
        node: FileNode,
        target: Target | None,
    ) -> str:
        """Return ' && cmd1 && cmd2' for the target's post-build commands."""
        commands = self._extra_build_commands(node, target, "post_build_commands")
        return " && " + " && ".join(commands) if commands else ""

    def _get_pre_build_prefix(
        self,
        node: FileNode,
        target: Target | None,
    ) -> str:
        """Return 'cmd1 && cmd2 && ' for the target's pre-build commands."""
        commands = self._extra_build_commands(node, target, "pre_build_commands")
        return " && ".join(commands) + " && " if commands else ""

    def _expand_command_fallback(
        self,
        _node: FileNode,
        build_info: dict[str, Any],
        env: Environment | None,
    ) -> str:
        """Fallback command expansion when build_info["command"] is not set
        (manually-created _build_info or nodes that bypassed project.resolve()).
        """
        tool_name = build_info.get("tool", "unknown")
        command_var = build_info.get("command_var", "cmdline")
        context = build_info.get("context")

        # Check for context overrides (archive/install tools)
        context_overrides: dict[str, Any] = {}
        if context is not None and hasattr(context, "get_env_overrides"):
            context_overrides = context.get_env_overrides()

        # Default command
        command = f"echo 'No command for {tool_name}_{command_var}'"

        if env is not None:
            tool_config = getattr(env, tool_name, None)
            if tool_config is not None:
                cmd_template = getattr(tool_config, command_var, None)
                if cmd_template:
                    # Set context overrides on tool config
                    if context_overrides:
                        for key, val in context_overrides.items():
                            setattr(tool_config, key, val)

                    # Expand using subst
                    command = env.subst(cmd_template, shell="ninja")
        else:
            # Try standalone tools. Their context supplies what subst() would
            # have ($install.destdir and friends); it has to be applied to the
            # tokens, before quoting escapes the dollar it matches on.
            from pcons.core.subst import to_shell_command
            from pcons.tools.tool import standalone_tool_tokens

            tokens = standalone_tool_tokens(tool_name, command_var)
            if tokens is not None:
                if context_overrides:
                    tokens = apply_context_overrides(
                        tokens, tool_name, context_overrides
                    )
                command = to_shell_command(
                    self._relativize_command_tokens(tokens), shell="ninja"
                )

        return command

    def _write_pools(self, f: TextIO, project: Project) -> None:
        """A pool for each target whose ``max_jobs`` option caps how many of
        its build steps run at once."""
        self._pools = {}
        for target in project.targets:
            depth = target.get_option("max_jobs")
            if depth is None:
                continue
            if not isinstance(depth, int) or isinstance(depth, bool) or depth < 1:
                raise PconsValueError(
                    f"'{target.name}' sets max_jobs to {depth!r}; it takes a "
                    f"whole number of build steps, 1 or more."
                )
            name = "max_jobs_" + re.sub(r"\W", "_", target.qualified_name)
            self._pools[id(target)] = name
            f.write(f"pool {name}\n  depth = {depth}\n\n")

    def _write_builds(self, f: TextIO, project: Project) -> None:
        """Write build statements for all targets."""
        f.write("# Build statements\n")

        written_nodes: set[Path] = set()

        for target in project.targets:
            self._write_target_builds(f, target, project, written_nodes)

        # Also write builds for nodes tracked in environments
        for env in project.environments:
            for node in getattr(env, "_created_nodes", []):
                if isinstance(node, FileNode) and (
                    node.builder is not None
                    or getattr(node, "_build_info", None) is not None
                ):
                    if node.path not in written_nodes:
                        self._write_build_statement(f, node, None, project)
                        written_nodes.add(node.path)

        f.write("\n")

    def _write_target_builds(
        self, f: TextIO, target: Target, project: Project, written_nodes: set[Path]
    ) -> None:
        """Write build statements for a single target."""
        for node in self._get_target_build_nodes(target):
            if node.path not in written_nodes:
                self._write_build_statement(f, node, target, project)
                written_nodes.add(node.path)

    def _write_build_statement(
        self,
        f: TextIO,
        node: FileNode,
        target: Target | None,
        project: Project | None = None,
    ) -> None:
        """Write a single build statement.

        Multi-output builds use Ninja's implicit output syntax:
        build out1 out2 | implicit_out: rule deps
        """
        build_info = getattr(node, "_build_info", None)
        if build_info is None:
            return

        # Skip secondary nodes from multi-output builds (they reference primary_node)
        if "primary_node" in build_info:
            return

        sources = cast(list[Node], build_info.get("sources", []))

        env: Environment | None = None
        if target:
            env = target._env
        elif project:
            env = self._find_env_for_node(node, project)

        rule_name, _command = self._resolve_rule_key(node, build_info, target, env)

        # Handle multi-output builds from generic commands
        all_targets = build_info.get("all_targets")
        outputs_info = build_info.get("outputs")

        if all_targets and len(cast(list[Node], all_targets)) > 1:
            # Generic command with multiple outputs
            target_nodes = cast(list[FileNode], all_targets)
            output = " ".join(self._ref(t, output=True) for t in target_nodes)
        elif outputs_info:
            # Multi-output build (from MultiOutputBuilder)
            explicit_outputs: list[str] = []
            implicit_outputs: list[str] = []

            for _name, info in outputs_info.items():
                path = self._ref(info["path"], built=True)
                if info.get("implicit", False):
                    implicit_outputs.append(path)
                else:
                    explicit_outputs.append(path)

            output = " ".join(explicit_outputs)
            if implicit_outputs:
                output += " | " + " ".join(implicit_outputs)
        else:
            # Single-output build
            output = self._ref(node, output=True)

        # Explicit dependencies (sources + library dependencies)
        # Start with sources from build_info
        explicit_deps_list = [self._ref(s) for s in sources if isinstance(s, FileNode)]

        # Add any additional explicit deps (e.g., libraries for linking)
        # that aren't already in sources
        source_paths_set = {s.path for s in sources if isinstance(s, FileNode)}
        for dep in node.explicit_deps:
            if isinstance(dep, FileNode) and dep.path not in source_paths_set:
                explicit_deps_list.append(self._ref(dep))

        explicit_deps = " ".join(explicit_deps_list)

        # Implicit dependencies (from node.implicit_deps)
        implicit_deps = ""
        if node.implicit_deps:
            implicit = " ".join(
                self._ref(d) for d in node.implicit_deps if isinstance(d, FileNode)
            )
            if implicit:
                implicit_deps = f" | {implicit}"

        # Order-only dependencies (Ninja's `||`): must exist before this edge
        # runs, but changing one does not make it dirty. A dep that is already
        # explicit or implicit is stronger, so it never repeats here.
        order_only = ""
        if node.order_only_deps:
            stronger = {
                d.path
                for d in (*node.explicit_deps, *node.implicit_deps)
                if isinstance(d, FileNode)
            }
            ordered = " ".join(
                self._ref(d)
                for d in node.order_only_deps
                if isinstance(d, FileNode) and d.path not in stronger
            )
            if ordered:
                order_only = f" || {ordered}"

        f.write(
            f"build {output}: {rule_name} {explicit_deps}{implicit_deps}{order_only}\n"
        )

        pool = self._pools.get(id(target)) if target is not None else None
        if pool is not None:
            f.write(f"  pool = {pool}\n")

        # Dyndep attribute for module dependencies
        dyndep = build_info.get("dyndep")
        if dyndep:
            f.write(f"  dyndep = {self._escape_path(str(dyndep))}\n")

        depfile = build_info.get("depfile")
        if isinstance(depfile, PathToken) and not depfile.suffix:
            f.write(f"  depfile = {self._ref(depfile.path, built=True)}\n")

        self._write_build_variables(
            f,
            node,
            target,
            build_info,
            self._path_flags(env, build_info.get("tool", "")),
        )

    def _write_build_variables(
        self,
        f: TextIO,
        node: FileNode,
        target: Target | None,
        build_info: dict[str, object],
        path_flags: frozenset[str] = frozenset(),
    ) -> None:
        """Write per-build variables for a build statement.

        $in/$out are never written — ninja sets them from the build
        statement. Multi-output builds get out_<name> variables; generic
        commands get source_N/target_N for indexed access.

        An edge with a ``cwd`` writes those paths as seen from there: they
        exist only to be read by that edge's command, which runs there.
        """
        sources = cast(list[Node], build_info.get("sources", []))
        cwd = cast("Path | None", build_info.get("cwd"))

        def get_source_path(s: FileNode) -> str:
            return self._text(s.path, built=self._built(s), cwd=cwd)

        def get_target_path(node: FileNode) -> str:
            return self._text(node.path, built=self._built(node, output=True), cwd=cwd)

        source_file_nodes = [s for s in sources if isinstance(s, FileNode)]

        all_targets = build_info.get("all_targets")
        if all_targets:
            for i, src in enumerate(source_file_nodes):
                path = self._escape_ninja_value(get_source_path(src))
                f.write(f"  source_{i} = {path}\n")
            target_nodes = cast(list[FileNode], all_targets)
            for i, tgt in enumerate(target_nodes):
                path = self._escape_ninja_value(get_target_path(tgt))
                f.write(f"  target_{i} = {path}\n")

        outputs_info = build_info.get("outputs")
        if outputs_info and isinstance(outputs_info, dict):
            target_index = 0
            for name, info in outputs_info.items():
                if isinstance(info, dict):
                    info_dict = cast(dict[str, Any], info)
                    out_path = self._escape_ninja_value(
                        self._text(info_dict["path"], built=True)
                    )
                    f.write(f"  out_{name} = {out_path}\n")
                    # target_N supports TargetPath(index=N) in commands.
                    # Numbered over the explicit outputs only: those are what
                    # $out holds and what the command expansion counted when
                    # it resolved these indices, so an implicit output in the
                    # middle must not take a number. It stays reachable as
                    # out_<name>.
                    if not info_dict.get("implicit", False):
                        f.write(f"  target_{target_index} = {out_path}\n")
                        target_index += 1

        # $out_basename, for a TargetPath(basename=True) in the command. Only
        # when one is present: emitting it for every edge would add a line per
        # compile for the benefit of the few links that name it.
        if self._wants_out_basename(build_info):
            f.write(
                f"  out_basename = {self._escape_for_ninja_variable(node.path.name)}\n"
            )

        # Per-node values the toolchain attached (MODULE_NAME, QMLURI, ...).
        # They live here rather than in the rule so one rule serves every node
        # built from the same template.
        node_vars = build_info.get("vars")
        if node_vars and isinstance(node_vars, dict):
            for name, value in cast("dict[str, object]", node_vars).items():
                self._check_node_var_name(name, node)
                text = self._render_node_var(
                    value, cwd, path_flags, edge=self._edge_label(node, target)
                )
                f.write(f"  {name} = {text}\n")

        # Custom per-build variables from build_info (legacy support)
        custom_vars = build_info.get("variables")
        if custom_vars and isinstance(custom_vars, dict):
            for var_name, var_value in custom_vars.items():
                if var_value:  # Only write non-empty values
                    escaped_value = self._escape_for_ninja_variable(str(var_value))
                    f.write(f"  {var_name} = {escaped_value}\n")

    #: Names the generator defines itself; a per-node variable may not shadow
    #: one, or the edge's own paths would be rewritten by its value.
    _RESERVED_VARS = frozenset({"in", "out", "topdir", "out_basename"})

    @classmethod
    def _check_node_var_name(cls, name: str, node: FileNode) -> None:
        if name in cls._RESERVED_VARS or re.fullmatch(r"(source|target)_\d+", name):
            raise PconsValueError(
                f"Per-node variable {name!r} on {node.path} shadows one the "
                f"generator defines. Pick another name: ninja would use this "
                f"value where the edge's own paths belong."
            )

    def _render_node_var(
        self,
        value: object,
        cwd: Path | None,
        path_flags: frozenset[str],
        *,
        edge: str = "",
    ) -> str:
        """One per-node value as ninja variable text.

        The same shapes a command carries — a plain string, a PathToken, or a
        list of either — so it goes through the same relativization and
        quoting the command tokens do.
        """
        from pcons.core.subst import to_shell_command

        tokens = value if isinstance(value, list) else [value]
        return to_shell_command(
            self._relativize_command_tokens(
                cast("list[str]", tokens), cwd=cwd, path_flags=path_flags, edge=edge
            ),
            shell="ninja",
        )

    @staticmethod
    def _wants_out_basename(build_info: dict[str, object]) -> bool:
        """Whether this edge's command names ``$out_basename``."""
        from pcons.core.subst import TargetPath

        command = build_info.get("command")
        if not isinstance(command, list):
            return False
        return any(
            isinstance(token, TargetPath) and token.basename for token in command
        )

    def _write_regen(self, f: TextIO, project: Project, ninja_file: Path) -> None:
        """Write the self-regeneration edge (``generator = 1``).

        Ninja brings its own manifest up to date before running anything else,
        and re-reads it if it changed — so editing the build script, or any
        file the build description read, re-runs pcons automatically. Those
        inputs may themselves be build outputs, which is what makes staged
        generation work (see ``Project.generated_input``).
        """
        from pcons.core import invocation
        from pcons.core.subst import to_shell_command

        deps = project.configure_dependencies
        if not deps:
            return

        inv = invocation.current()
        if inv is None:
            trace("generate", "No recorded invocation; skipping regen rule")
            return
        argv = inv.command(root_dir=project.root_dir, run_dir=ninja_file.parent)
        if argv is None:
            trace("generate", "Invocation not reconstructable; skipping regen rule")
            return

        manifest = self._ref(ninja_file, built=True)
        dep_refs = " ".join(sorted(self._manifest_dep_ref(d) for d in deps))

        f.write("# Re-run pcons when the build description changes\n")
        f.write("rule pcons_regen\n")
        f.write(f"  command = {to_shell_command(argv, shell='ninja')}\n")
        f.write("  description = Regenerating $out\n")
        f.write("  generator = 1\n")
        f.write("  pool = console\n")
        f.write(f"build {manifest}: pcons_regen | {dep_refs}\n")
        f.write("\n")

    def _manifest_dep_ref(self, path: Path) -> str:
        """Render a configure dependency for the regen edge.

        Build-tree inputs must match how their producing edge names them
        (relative to the build dir); source-tree inputs are referenced through
        ``$topdir`` like any other source.
        """
        return self._ref(path, built=False)

    def _write_aliases(self, f: TextIO, project: Project) -> None:
        """Write phony rules for aliases, merged across the project tree."""
        aliases = project.tree_aliases
        if not aliases:
            return

        f.write("# Aliases\n")
        for name, nodes in aliases.items():
            members: list[str] = []
            for t in nodes:
                if isinstance(t, AliasNode):
                    # An alias may group other aliases: a phony rule can name
                    # another phony target directly. Alias() rejects cycles.
                    members.append(t.alias_name)
                elif isinstance(t, FileNode):
                    members.append(self._ref(t, output=True))
            if members:
                f.write(f"build {name}: phony {' '.join(members)}\n")
        f.write("\n")

    def _write_tests(self, f: TextIO, project: Project) -> None:
        """Write ``test-build`` (compile tests) and ``test`` (run them) phonies.

        Emits nothing if the project declared no tests. The runner is invoked
        as ``python -m pcons.test_runner`` because the ``pcons`` script may
        not be on PATH (e.g. ``uvx pcons``).
        """
        test_targets = [t for t in project.targets if t.target_type == "test"]
        if not test_targets:
            return

        program_outputs: list[str] = []
        seen: set[str] = set()
        for test_target in test_targets:
            for dep in test_target.dependencies:
                for node in dep.output_nodes:
                    if isinstance(node, FileNode):
                        out = self._ref(node, output=True)
                        if out not in seen:
                            seen.add(out)
                            program_outputs.append(out)

        f.write("# Tests\n")
        if program_outputs:
            f.write(f"build test-build: phony {' '.join(program_outputs)}\n")
        else:
            f.write("build test-build: phony\n")

        # `pool = console` keeps runner output unbuffered and serial. Embed
        # the Python running pcons itself so the runner can import `pcons`.
        # Shell-quote (not just ninja $-escaping) so an interpreter path with
        # spaces survives: ninja unescapes "$ " to a bare space, which the
        # shell would split on.
        from pcons.core.subst import to_shell_command

        python_exe = to_shell_command(
            [sys.executable.replace("\\", "/")], shell="ninja"
        )
        f.write("rule pcons_test\n")
        f.write(
            f"  command = {python_exe} -m pcons.test_runner "
            "--manifest=tests.json --no-color\n"
        )
        f.write("  pool = console\n")
        f.write("  description = Running tests\n")
        f.write("build test: pcons_test | test-build\n")
        f.write("\n")

    def _write_defaults(self, f: TextIO, project: Project) -> None:
        """Write the default targets and the 'all' phony target.

        Both sets come from `decide_build_tiers`: which targets a plain
        `ninja` builds and which `ninja all` does is one decision, made in
        core, not a rule each generator knows.
        """
        from pcons.core.tiers import decide_build_tiers

        tiers = decide_build_tiers(project)

        def outputs(targets: list[Target]) -> list[str]:
            return [
                self._ref(node, output=True)
                for target in targets
                for node in target.output_nodes
                if isinstance(node, FileNode)
            ]

        f.write("# Default targets\n")
        all_outputs = outputs(tiers.all_targets)
        default_outputs = outputs(tiers.default_targets)

        if all_outputs:
            # 'all' builds every target but the manual ones
            f.write(f"build all: phony {' '.join(all_outputs)}\n")

        if default_outputs:
            f.write(f"default {' '.join(default_outputs)}\n")
        elif project.targets:
            # Nothing is in the default tier, so a plain ninja builds
            # nothing: not the steps in `all`, and not ninja's own choice of
            # every final output, which could include a manual target.
            f.write("build pcons-nothing: phony\n")
            f.write("default pcons-nothing\n")
        # A build that creates nodes directly, registering no target at all,
        # writes no default line: ninja then builds every final output,
        # which is what such a build means.

    def _text(self, path: Path | str, *, built: bool, cwd: Path | None = None) -> str:
        """*path* as a command sees it, unescaped.

        From the build directory, a target's file is relative to it and a
        source's goes through ``$topdir``. An edge with a *cwd* runs there,
        so its paths are relative to that instead, with native separators on
        Windows: such an edge's ``&&`` routes it through cmd.exe, which reads
        ``build/tool.exe`` as ``build`` with a ``/tool.exe`` switch.
        """
        text = self._resolver.path_text(path, built=built, run_dir=cwd, top=TOPDIR)
        if cwd is not None and get_platform().is_windows:
            return text.replace("/", "\\")
        return text

    def _ref(
        self,
        node: FileNode | Path | str,
        *,
        built: bool | None = None,
        output: bool = False,
    ) -> str:
        """A file as a build statement names it: :meth:`_text`, escaped.

        For a node, *built* is read off it (see :meth:`_built`); a bare path
        must say.
        """
        if isinstance(node, FileNode):
            text = self._text(node.path, built=self._built(node, output=output))
        else:
            assert built is not None
            text = self._text(node, built=built)
        if text == TOPDIR or text.startswith(TOPDIR + "/"):
            return TOPDIR + self._escape_path(text[len(TOPDIR) :])
        return self._escape_path(text)

    def _escape_path(self, path: Path | str) -> str:
        """Escape a path for use in Ninja files.

        Ninja requires escaping of $, :, and whitespace.
        Always uses forward slashes for cross-platform compatibility.
        """
        path_str = str(path)
        # Normalize to forward slashes (Ninja handles them on all platforms)
        path_str = path_str.replace("\\", "/")
        # Escape special characters
        return self.ESCAPE_CHARS.sub(r"$\1", path_str)

    def _warn_build_dir_in_command(self, token: str) -> None:
        """Warn once about a build-dir-relative path written into a command.

        A command runs *in* the build directory, while ``project.build_dir``
        is relative to the project *root* — so interpolating it names a
        directory one level too deep: ``build/tool`` looks for
        ``build/build/tool`` at run time. Nothing checks it; a tool that only
        reads the path finds nothing and carries on.

        The spellings that work are ``$SRCDIR/...`` for a source-tree file, a
        marker or ``PathToken`` for something this build produces, or
        ``cwd=`` to move the whole command — so an edge that names a ``cwd``
        is left alone, since there the frame is explicit and deliberate.

        A path really is build-dir-relative once in a while (a directory named
        ``build`` *inside* the build directory). Set the build variable
        ``PCONS_WARN_BUILD_DIR_PATHS=0`` to silence this.
        """
        if not self._build_dir_parts or token in self._warned_build_dir_paths:
            return
        from pcons.core.errors import ConfigureError
        from pcons.core.vars import get_var

        try:
            warn = get_var("PCONS_WARN_BUILD_DIR_PATHS", True)
        except ConfigureError:
            # A switch that silences a warning must not be able to fail
            # generation, so an unreadable value just leaves the warning on.
            warn = True
        if not warn:
            return
        build_dir = "/".join(self._build_dir_parts)
        # Only where a path can start: the token itself, or after a separator
        # like "-Wl," or "--out=". Not after a "/", which is already anchored.
        if not re.search(rf"(?:^|[=,:\s]){re.escape(build_dir)}/", token):
            return
        self._warned_build_dir_paths.add(token)
        logger.warning(
            "Command token names a path under %r, but a command runs *in* the "
            "build directory, so this resolves to %s/%s/...:\n  %s\n"
            "  Use $SRCDIR/... for a source file, a Path or PathToken for "
            "something this build produces, or cwd= to move the command. Set "
            "PCONS_WARN_BUILD_DIR_PATHS=0 if the path is right as written.",
            build_dir,
            build_dir,
            build_dir,
            token,
        )

    def _warn_absolute_in_tree(
        self, flag: str, path_flags: frozenset[str], edge: str = ""
    ) -> None:
        """Warn once per path that a flag carries absolutely from inside the
        project tree.

        pcons rewrites the paths in flags it recognizes to ``$topdir/...`` so
        build.ninja stays relocatable and shareable between checkouts. A path
        it couldn't see through — a flag spelling we don't know, or one
        assembled by hand — silently defeats that, and silence is the real
        problem. Paths outside the tree (SDKs, system prefixes) are fine and
        stay quiet. The warning names the path and the edge, and shows the
        flag only when it's short: a hand-joined token can be a whole flag
        list.
        """
        if self._project_root is None:
            return
        root = str(self._project_root)
        found = re.search(re.escape(root) + r"[^\s\"']*", flag)
        if found is None:
            return
        path = found.group(0)
        if path in self._warned_absolute_paths:
            return
        self._warned_absolute_paths.add(path)
        shown = flag if len(flag) <= _SHORT_FLAG else f"{flag[:_SHORT_FLAG]}..."
        logger.warning(
            "An absolute path inside the project tree makes build.ninja not "
            "relocatable:\n  %s\n  in %s, in the flag %s\n"
            "  pcons rewrites paths in the flags it knows for this tool (%s). "
            "For anything else, use the tool's includes/libdirs lists or a "
            "PathToken.",
            path,
            edge or "a command",
            shown,
            ", ".join(sorted(path_flags)) or "none",
        )

    @staticmethod
    def _edge_label(node: FileNode, target: Target | None) -> str:
        """How a warning names a build edge: its target, and what it writes."""
        written = node.path.as_posix()
        return f"target {target.name} ({written})" if target is not None else written

    def _relativize_command_tokens(
        self,
        tokens: list[str] | list[CommandToken],
        *,
        source_count: int = 0,
        target_count: int = 0,
        cwd: Path | None = None,
        path_flags: frozenset[str] = frozenset(),
        edge: str = "",
    ) -> list[str]:
        """Relativize command tokens for ninja execution.

        *edge* says which build edge the tokens belong to, for warnings.

        SourcePath/TargetPath markers become $in/$out (or $source_N/$target_N
        in indexed mode), PathTokens are relativized, and a plain string that
        starts with one of *path_flags* has its path relativized.

        A slice marker (``${SOURCES[2:]}``) expands to the indexed references
        it covers, which is why the counts are needed: ninja has no way to
        say "the rest of the inputs".

        With *cwd*, every path is rendered as seen from there instead of from
        the build directory. $in/$out can't be: they are ninja's own view of
        the edge, which has to stay build-relative for dependency tracking.
        So a cwd edge uses the per-edge $source_N/$target_N variables, which
        the build statement writes relative to the same directory.
        """
        from pcons.core.subst import SourcePath, TargetPath

        # An explicit index on any marker (even 0) switches all unindexed
        # markers of that type to indexed mode. A slice renders its own indexed
        # references but does not change a neighbouring $in/$out marker.
        has_indexed_source = any(
            isinstance(t, SourcePath) and t.index is not None for t in tokens
        )
        has_indexed_target = any(
            isinstance(t, TargetPath) and t.index is not None for t in tokens
        )

        result: list[str] = []
        expect_path = False
        for token in tokens:
            if expect_path:
                # Argument of a path flag spelled as two tokens ("-isystem",
                # "/abs/path"): relativize it as the bare path it is. Only
                # when absolute — a relative argument may not be a path at
                # all, and rewriting it would change its meaning.
                expect_path = False
                if isinstance(token, str) and Path(token).is_absolute():
                    result.append(self._text(token, built=False, cwd=cwd))
                    continue
            if isinstance(token, SourcePath):
                if token.is_slice:
                    result.extend(self._slice_refs(token, "source", source_count))
                    continue
                if token.index is None and cwd is not None:
                    # $in has no cwd-relative spelling; name the inputs one by
                    # one instead, which is what an unbounded slice does.
                    result.extend(self._slice_refs(token, "source", source_count))
                    continue
                if token.index is not None or has_indexed_source:
                    ninja_var = f"$source_{token.index or 0}"
                elif (token.prefix or token.suffix) and source_count > 1:
                    # Text attached to $in would wrap the whole list; it
                    # belongs to each input, so name them one by one.
                    result.extend(self._slice_refs(token, "source", source_count))
                    continue
                else:
                    ninja_var = "$in"
                result.append(f"{token.prefix}{ninja_var}{token.suffix}")
            elif isinstance(token, TargetPath):
                if token.basename:
                    # A per-edge variable, so the rule text is the same for
                    # every target and they share one rule. Deliberately not
                    # $target_N: an index here would flip has_indexed_target
                    # and rewrite this command's other markers with it.
                    result.append(f"{token.prefix}$out_basename{token.suffix}")
                    continue
                if token.is_slice:
                    result.extend(self._slice_refs(token, "target", target_count))
                    continue
                if token.index is None and cwd is not None:
                    result.extend(self._slice_refs(token, "target", target_count))
                    continue
                if token.index is not None or has_indexed_target:
                    ninja_var = f"$target_{token.index or 0}"
                elif (token.prefix or token.suffix) and target_count > 1:
                    # Same for attached text and several outputs. Only such
                    # edges define $target_N; a link or compile has one
                    # output and keeps $out, so its rule stays shared.
                    result.extend(self._slice_refs(token, "target", target_count))
                    continue
                else:
                    ninja_var = "$out"
                result.append(f"{token.prefix}{ninja_var}{token.suffix}")
            elif isinstance(token, NodeVar):
                # The value goes on the build statement, so the rule text is
                # the same for every node that uses this template.
                result.append(f"${token.name}")
            elif isinstance(token, ColorFlag):
                if self._color:
                    result.append(token.flag)
            elif isinstance(token, PathToken):
                result.append(
                    token.relativize(
                        lambda p: self._text(p, built=False, cwd=cwd),
                        executable=self._executable_form,
                    )
                )
            else:
                s = str(token)
                if "$SRCDIR" in s:
                    # $SRCDIR and $topdir both mean the project source root.
                    # The token is explicitly rooted, so it skips the path
                    # relativization below — which would treat the literal
                    # "$topdir" as a path component and root it a second
                    # time ("-I$topdir/$topdir/...").
                    srcdir = self._text(
                        self._resolver.project_root, built=False, cwd=cwd
                    )
                    result.append(s.replace("$SRCDIR", srcdir))
                    continue
                # A bare path flag takes its path as the next token
                expect_path = s in path_flags
                relativized = relativize_path_flag(
                    s, path_flags, lambda p: self._text(p, built=False, cwd=cwd)
                )
                if relativized.startswith("-"):
                    self._warn_absolute_in_tree(relativized, path_flags, edge)
                if cwd is None:
                    self._warn_build_dir_in_command(relativized)
                result.append(relativized)
        return result

    @staticmethod
    def _slice_refs(token: Any, kind: str, count: int) -> list[str]:
        """The indexed references a marker covers, one token each.

        Ninja has no "rest of the inputs" variable, so a slice is written out
        as ``$source_2 $source_3 ...`` for this edge's actual count. Edges
        with different counts therefore get different rules; that is fine for
        the code-generation commands slices exist for. An unindexed marker has
        no range at all, so this spells out every reference — which is what a
        cwd edge needs in place of ``$in``/``$out``.
        """
        start, stop, _ = slice(token.start, token.stop).indices(count)
        return [f"{token.prefix}${kind}_{i}{token.suffix}" for i in range(start, stop)]

    def _escape_ninja_value(self, token: str) -> str:
        """Escape a token for a Ninja variable value, separators untouched.

        Ninja escaping (space -> $ , colon -> $:, dollar -> $$) works
        consistently across platforms, unlike shell quoting; $topdir
        references are preserved.

        Path separators are left exactly as they came. A value like
        ``target_0`` is read back by the edge's own command, and cmd.exe
        will not run a program whose path uses forward slashes -- it
        reads the first one as the start of a switch.
        """
        # Shield $topdir from the $$ escaping below
        token = token.replace("$topdir", "\x00TOPDIR\x00")

        token = token.replace("$", "$$")
        token = token.replace(" ", "$ ")
        token = token.replace(":", "$:")

        # Restore $topdir
        return token.replace("\x00TOPDIR\x00", "$topdir")

    def _escape_for_ninja_variable(self, token: str) -> str:
        """Escape a token for a Ninja variable value, in ninja's own spelling.

        As :meth:`_escape_ninja_value`, and additionally normalizes
        backslashes to forward slashes -- for values ninja itself reads
        rather than ones handed to a command.
        """
        return self._escape_ninja_value(token.replace("\\", "/"))
