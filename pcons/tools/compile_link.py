# SPDX-License-Identifier: MIT
"""Compile-link factory for building programs and libraries.

CompileLinkFactory resolves compile-then-link targets (Program,
StaticLibrary, SharedLibrary, Object). It implements the NodeFactory
protocol; the core resolver dispatches to it via the builder registry.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, NamedTuple

from pcons.core.builder import output_label
from pcons.core.debug import is_enabled, trace, trace_value
from pcons.core.errors import OutputCollisionError, PconsError, PconsValueError
from pcons.core.graph import strongly_connected_components
from pcons.core.node import BuildInfo, FileNode, Node, OutputInfo
from pcons.core.paths import affix_filename
from pcons.core.subst import PathToken, TargetPath
from pcons.toolchains.build_context import CompileLinkContext
from pcons.tools.pch import PrecompiledHeaderBuild, PrecompiledHeaders
from pcons.tools.requirements import (
    EffectiveRequirements,
    compute_effective_requirements,
    tool_language,
)
from pcons.tools.toolchain import (
    LinkNeeds,
    declares_import_library,
    link_language_rank,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pcons.core.environment import Environment
    from pcons.core.project import Project
    from pcons.core.subst import FlagToken
    from pcons.core.target import Target
    from pcons.tools.toolchain import AuxiliaryInputHandler, SourceHandler, Toolchain


# Suffixes for files that belong on a C/C++ link command line.
# Anything not in this set produced by a transitively-linked dep
# (typically a generated header) is treated as a build-order dep,
# not a link input.
_LINK_INPUT_SUFFIXES = frozenset(
    {".a", ".lib", ".o", ".obj", ".so", ".dylib", ".dll", ".tbd"}
)


def _is_link_input(path: Path) -> bool:
    """True if `path` should be passed to the linker as an input."""
    if path.suffix in _LINK_INPUT_SUFFIXES:
        return True
    # Versioned shared libs: libfoo.so.1.2.3, libfoo.1.dylib, etc.
    return ".so" in path.suffixes or ".dylib" in path.suffixes


# Sources that aren't compiled but are still meaningful on a link command
# line: linker scripts and MSVC compiled resources, on top of the prebuilt
# objects and libraries _is_link_input() already covers. A source with no
# compile handler and no entry here is a mistake, not a link input.
_UNCOMPILED_LINK_SUFFIXES = frozenset({".ld", ".lds", ".res"})


def _is_linker_passthrough(path: Path) -> bool:
    """True if a source with no compile handler still belongs to the linker."""
    return _is_link_input(path) or path.suffix.lower() in _UNCOMPILED_LINK_SUFFIXES


def target_kind_suffix(target_type: str | None) -> str:
    """The part of a build subdirectory name that says which kind of target
    owns it: ``".static"``, ``".shared"``, ``".object"``, ``".metal"``.

    A program gets none, so ``obj.myapp/`` stays what it always was. Every
    other kind takes its target type with ``_library`` dropped, which is
    what lets one name belong to a program and a library at once: their
    objects then have nowhere to collide.
    """
    if not target_type or target_type == "program":
        return ""
    return "." + target_type.removesuffix("_library")


def object_subdir(source_dir: PurePath) -> list[str]:
    """Where under a target's object directory a source in *source_dir*
    (a node path) puts its object: the same directories, minus any ``..``.

    A source outside the project has a rooted path; its root is dropped,
    or the object would land beside the source: joining ``C:\\...`` onto
    the object directory gives ``C:\\...`` back. A Windows drive stays as a
    directory of its own, so ``C:`` and ``D:`` sources can't collide.
    """
    parts = list(source_dir.parts[1:] if source_dir.anchor else source_dir.parts)
    drive = source_dir.drive.strip("\\/").rstrip(":").replace("\\", "_")
    return ([drive] if drive else []) + [p for p in parts if p != ".."]


def object_dir_name(target: Target) -> str:
    """The subdirectory of ``target.build_dir`` holding *target*'s objects.

    An anonymous target has no name to put in it: an unnamed ``Object``'s
    object goes in ``obj.object/``.
    """
    name = "" if target.anonymous else f".{target.name}"
    return f"obj{name}{target_kind_suffix(target.target_type)}"


def _compilers_by_language_priority(env: Environment) -> list[str]:
    """Tool names in *env* with an Object builder, strongest language first.

    Same ordering pcons uses to pick a linker, so the compiler suggested for
    an unrecognized extension is the environment's most capable one (C++
    ahead of C) rather than whichever was configured first.
    """

    def rank(name: str) -> int:
        for toolchain in env.toolchains:
            tool = toolchain.tools.get(name)
            if tool is not None:
                builder = tool.builders().get("Object")
                if builder is not None:
                    return -link_language_rank(builder.language or "")
        return 0

    names = [
        name
        for name in env.tool_names()
        if name != "link" and hasattr(getattr(env, name, None), "Object")
    ]
    return sorted(names, key=rank)


def _unhandled_source_error(
    target: Target, source: Path, env: Environment
) -> PconsError:
    """Explain why *source* can't be compiled, and how to compile it anyway.

    Raising here is what keeps an unhandled source from becoming one of the
    target's own output nodes, which would leave ninja demanding a rule for a
    file that sits in the source tree.
    """
    suffix = source.suffix or "(none)"
    lines = [
        f"Target '{target.name}': nothing in this environment compiles "
        f"'{source}' — no toolchain handles the '{suffix}' extension."
    ]

    for toolchain in env.toolchains:
        handler = toolchain.get_source_handler(suffix)
        if handler is not None and not env.has_tool(handler.tool_name):
            # A near miss: the toolchain knows the extension but the tool
            # that compiles it never made it into the environment.
            lines.append(
                f"  Toolchain '{toolchain.name}' compiles '{suffix}' with the "
                f"'{handler.tool_name}' tool, which this environment does not "
                f"have. Configure a toolchain that provides it, or add it with "
                f'env.add_tool("{handler.tool_name}").'
            )
            return PconsError("\n".join(lines), location=target.defined_at)

    for toolchain in env.toolchains:
        handled = toolchain.source_suffixes()
        known = " ".join(handled) if handled else "(nothing)"
        lines.append(f"  Toolchain '{toolchain.name}' compiles: {known}")

    compilers = _compilers_by_language_priority(env)
    example = compilers[0] if compilers else "cc"
    others = ", ".join(f"env.{n}" for n in compilers[1:3])
    # Written build-dir-relative, the base a target path is read against, so
    # copying this line back into the script doesn't re-raise the build-dir
    # prefix question it would otherwise pose.
    as_target = target.path_resolver.normalize_target_path(source)
    lines.append(
        f"Pick a compiler for it explicitly and pass the object along:\n"
        f'    obj = env.{example}.Object("{as_target}")'
        + (f"  # or {others}" if others else "")
        + f"\n    project.{target._builder_name or 'Program'}"
        f"('{target.name}', env, sources=[..., obj[0]])"
    )
    return PconsError("\n".join(lines), location=target.defined_at)


def _propagate_declared_deps(source: FileNode, obj_node: FileNode) -> None:
    """Carry a source file's declared dependencies onto its object node.

    Only for real sources. A *generated* source's dependencies are the
    producer's business: copying them here would recompile every consumer
    whenever the generator's input changed, even when the generated file came
    back byte-identical — defeating ``restat`` and ``write_if_different``.
    Ninja already orders the generator before the compile through the file
    itself.
    """
    if not source.implicit_deps:
        return
    if source.builder is not None or getattr(source, "_build_info", None) is not None:
        return
    obj_node.implicit_deps.extend(source.implicit_deps)


def _compiles(toolchain: Toolchain, language: str) -> bool:
    """Whether *toolchain* has a source handler for *language*."""
    for suffix in toolchain.source_suffixes():
        handler = toolchain.get_source_handler(suffix)
        if handler is not None and handler.language == language:
            return True
    return False


def _reads_link_command(toolchain: Toolchain, env: Environment) -> bool:
    """Whether *toolchain*'s driver takes the command line *env*'s link
    tool writes: every GNU-style driver shares one (gcc's, clang's,
    gfortran's, flang's), while swiftc and link.exe each have their own."""
    link = toolchain.tools.get("link")
    if link is None or not env.has_tool("link"):
        return False
    own = link.default_vars()
    return all(own.get(var) == env.link.get(var) for var in ("progcmd", "sharedcmd"))


def _build_library_dirs(target: Target, output_node: FileNode) -> tuple[str, ...]:
    """Where the shared libraries this build makes, which the link pulls
    in, are built, relative to the linked file: what a program running in
    the build tree needs to find them, as CMake's and Meson's build rpaths
    give it."""
    if target.get_option("build_rpath") is False:
        return ()
    here = output_node.path.parent
    dirs: dict[str, None] = {}
    for dep in target.transitive_link_dependencies():
        if dep.target_type == "shared_library" and dep.output_nodes:
            built = dep.output_nodes[0].path.parent
            dirs[Path(os.path.relpath(built, here)).as_posix()] = None
    return tuple(dirs)


def _link_contents(target: Target) -> tuple[list[FileNode], set[str]]:
    """The objects a link of *target* pulls in, and the languages imported
    libraries declare.

    Its own objects, and those of the static and object libraries on its
    link line, whichever environment built them. A shared library is
    linked already, with its own runtimes, so it adds neither (CMake
    propagates link languages through static libraries the same way).
    """
    objects = list(target.intermediate_nodes)
    declared: set[str] = set()
    for dep in target.transitive_link_dependencies():
        if getattr(dep, "is_imported", False):
            declared |= dep.required_languages
        elif dep.target_type in ("static_library", "object"):
            objects += dep.intermediate_nodes
    return objects, declared


class LinkDriver(NamedTuple):
    """Who links a target, and why (see _link_driver)."""

    language: str
    toolchain: Toolchain | None
    cmd: str | None  # the driver, when not the link tool's own command
    reason: str


def _link_driver(
    target: Target,
    env: Environment,
    languages: set[str],
    compiled_by: dict[str, Toolchain],
) -> LinkDriver:
    """The link language, the linking toolchain, its driver command (None
    for the link tool's own) and, for explain, why.

    A target is linked by the driver of its strongest language: the
    toolchain that compiled those objects, when its driver takes the link
    tool's command line, else the link tool's own toolchain (``g++`` for
    C++, ``gfortran`` for Fortran). A language with no driver (MSVC-ABI
    objects name their runtimes) passes to the next. A link tool set to
    something other than a compiler driver (link.exe, or a command the
    script chose) links as it is. ``target.link_language`` overrides the
    order. When the link tool's own driver links, the language is the one
    that driver compiles, so each toolchain states its objects' needs for
    the driver that really links.
    """
    owner = env.toolchain_for("link")
    if target.link_language is not None:
        language = target.link_language
        if not any(_compiles(tc, language) for tc in env.toolchains):
            names = ", ".join(tc.name for tc in env.toolchains) or "(none)"
            raise PconsError(
                f"Target '{target.name}' has link_language '{language}', but "
                f"none of its environment's toolchains ({names}) compiles it.",
                location=target.defined_at,
            )
        ranked = [language]
    else:
        ranked = sorted(languages, key=link_language_rank, reverse=True)
    if not ranked:
        return LinkDriver("c", owner, None, "no compiled sources")
    drivers = {
        getattr(env, name).get("cmd")
        for name in env.tool_names()
        if name != "link" and hasattr(getattr(env, name, None), "Object")
    }
    link_cmd = env.link.get("cmd") if env.has_tool("link") else None
    if link_cmd is None or link_cmd not in drivers:
        return LinkDriver(ranked[0], owner, None, "set env.link.cmd to change")
    for i, language in enumerate(ranked):
        compiler = compiled_by.get(language) or next(
            (tc for tc in env.toolchains if _compiles(tc, language)), None
        )
        for toolchain in dict.fromkeys(t for t in (compiler, owner) if t is not None):
            if toolchain is not owner and not _reads_link_command(toolchain, env):
                continue
            cmd = toolchain.link_driver(language, env)
            if cmd:
                reason = _driver_reason(target, ranked, i)
                if compiler is not None and toolchain is not compiler:
                    reason += f"; {compiler.name}'s driver can't take this link"
                return LinkDriver(
                    language, toolchain, None if cmd == link_cmd else cmd, reason
                )
    driving = next(
        (
            lang
            for name in env.tool_names()
            if name != "link"
            and getattr(env, name).get("cmd") == link_cmd
            and (lang := tool_language(env, name)) is not None
        ),
        ranked[0],
    )
    return LinkDriver(
        driving, owner, None, f"no compiler's driver links {ranked[0]} objects"
    )


def _driver_reason(target: Target, ranked: list[str], index: int) -> str:
    """Why the driver of ``ranked[index]`` links *target*."""
    if target.link_language is not None:
        return f"{target.link_language}, overridden by link_language"
    language = ranked[index]
    reason = (
        f"{language} leads {', '.join(ranked[index + 1 :])}"
        if index + 1 < len(ranked)
        else f"{language} objects"
    )
    if index:
        reason += f"; {', '.join(ranked[:index])} has no driver"
    if len(ranked) > 1:
        reason += "; set link_language to change"
    return reason


def _need_rows(needs: LinkNeeds) -> list[str]:
    """Each of *needs*, as explain shows it."""
    return [
        *(f"lib {lib}" for lib in needs.libs),
        *(f"libdir {d}" for d in needs.libdirs),
        *(f"framework {f}" for f in needs.frameworks),
        *(f"framework dir {d}" for d in needs.framework_dirs),
        *(f"rpath {d}" for d in needs.rpaths),
        *(f"build rpath {d}" for d in needs.relative_rpaths),
        *(f"object {o}" for o in needs.objects),
        *(f"{s} sanitizer runtime" for s in needs.sanitizers),
        *(["console subsystem"] if needs.console else []),
        *(f"leaves out {lib}" for lib in needs.excluded_default_libs),
    ]


class CompileLinkFactory:
    """Factory for compile-then-link targets (Program, Library, etc.).

    Implements the NodeFactory protocol. Handles:
    - Creating object nodes for each source file (compilation step)
    - Creating output nodes (libraries, programs) from objects (link step)
    - Object caching across targets with identical source + requirements
    - Source handler dispatch (tool-agnostic: delegates to toolchain)
    - Auxiliary input handling (.def files, etc.)
    - Language detection for linker selection
    """

    def __init__(self, project: Project) -> None:
        self.project = project
        # Object nodes shared between targets, keyed by source + compiler cmd
        # + effective requirements + environment (see _create_object_node).
        self._object_cache: dict[
            tuple[Path, str, tuple, Environment, Path | None], FileNode
        ] = {}
        # Grouped (whole-module) compile nodes, keyed by the sorted source
        # set + compiler cmd + effective requirements + environment.
        self._grouped_object_cache: dict[
            tuple[str, tuple[str, ...], str, tuple, Environment], FileNode
        ]
        self._grouped_object_cache = {}
        # Maps language -> list of (source_path, obj_node) pairs.
        # Populated by _create_object_node(); passed to toolchain after_resolve() hooks.
        self._source_obj_by_language: dict[str, list[tuple[Path, FileNode]]] = {}
        self._pch = PrecompiledHeaders(self)

    # -------------------------------------------------------------------------
    # NodeFactory protocol
    # -------------------------------------------------------------------------

    def resolve(self, target: Target, env: Environment | None) -> None:
        """Resolve a compile-link target.

        Steps:
        1. Compute effective requirements
        2. Create object nodes for each source (compilation)
        3. Create output node (library/program) from objects (linking)
        """
        if env is None:
            if target.target_type == "interface":
                return
            logger.debug("Skipping target '%s' without env", target.name)
            return

        if not env.toolchains and target.target_type != "interface":
            raise PconsError(
                f"Target '{target.name}' requires a toolchain but the "
                f"environment has none configured. "
                f"Use project.Environment(toolchain=find_c_toolchain()) "
                f"to create an environment with a compiler.",
                location=target.defined_at,
            )

        trace("resolve", "Resolving target: %s", target.name)

        # A Target passed in sources= contributes its outputs, which exist by
        # now: dependencies resolve first. This has to happen before the
        # objects below are created, which is why it is not in
        # resolve_pending() — by then the compile step has already run.
        self._adopt_pending_sources(target)

        if is_enabled("resolve"):
            trace_value("resolve", "defined_at", target.defined_at)
            trace_value("resolve", "type", target.target_type)
            trace_value("resolve", "sources", [str(s.name) for s in target.sources])
            trace_value(
                "resolve", "dependencies", [d.name for d in target.dependencies]
            )

        # Sources added with add_sources(..., env=...) compile with their own
        # environment; everything else uses the target's. Each source's
        # requirements start from its own tool's environment settings (a C
        # source gets env.cc's includes, not env.cxx's), and are computed
        # once per environment, tool and compiling toolchain.
        requirements: dict[tuple[int, str | None, int], EffectiveRequirements] = {}

        def effective_for(
            source_env: Environment,
            found: tuple[SourceHandler, Toolchain] | None = None,
        ) -> EffectiveRequirements:
            tool_name, toolchain = (
                (found[0].tool_name, found[1]) if found else (None, None)
            )
            key = (id(source_env), tool_name, id(toolchain))
            cached = requirements.get(key)
            if cached is None:
                cached = self._compute_requirements(
                    target, source_env, tool_name, toolchain
                )
                requirements[key] = cached
            return cached

        effective = effective_for(env)

        if is_enabled("resolve"):
            trace("resolve", "  Effective requirements:")
            trace_value("resolve", "includes", [str(p) for p in effective.includes])
            trace_value("resolve", "defines", effective.defines)
            trace_value("resolve", "compile_flags", effective.compile_flags)

        language = self._determine_language(target, env)
        if language:
            target.required_languages.add(language)

        auxiliary_inputs: list[tuple[FileNode, str, AuxiliaryInputHandler]] = []

        # Create object nodes for each source (delegated to helper methods).
        # Sources whose handler sets group_sources compile together in ONE
        # node per (toolchain, tool) group — whole-module compilation.
        trace("resolve", "  Creating object nodes for %d sources", len(target.sources))
        grouped: dict[
            tuple[int, str, int],
            tuple[SourceHandler, Toolchain, Environment, list[FileNode]],
        ]
        grouped = {}
        # Each precompiled header this target's compiles use, by identity.
        pchs: dict[int, PrecompiledHeaderBuild] = {}
        for source in target.sources:
            if isinstance(source, FileNode):
                source_env = target._source_envs.get(source.path, env)

                aux_handler = self._get_auxiliary_input_handler(source.path, source_env)
                if aux_handler is not None:
                    flag = aux_handler.flag_template.replace("$file", str(source.path))
                    auxiliary_inputs.append((source, flag, aux_handler))
                    trace("resolve", "    %s -> auxiliary input", source.path)
                    continue

                found = self._get_source_handler_with_toolchain(source.path, source_env)
                if found is not None and found[0].group_sources:
                    handler, toolchain = found
                    # Whole-module groups are per environment too: sources
                    # compiled with different flags can't share one command.
                    key = (id(toolchain), handler.tool_name, id(source_env))
                    grouped.setdefault(key, (handler, toolchain, source_env, []))[
                        3
                    ].append(source)
                    continue

                source_effective = effective_for(source_env, found)
                pch = (
                    self._pch.for_source(target, found, source_effective, env)
                    if found is not None and source_env is env
                    else None
                )
                if pch is not None:
                    pchs[id(pch)] = pch
                obj_node = self._create_object_node(
                    target, source, source_effective, source_env, pch
                )
                if obj_node:
                    target.intermediate_nodes.append(obj_node)
                    trace("resolve", "    %s -> %s", source.path, obj_node.path)

        for handler, toolchain, group_env, sources in grouped.values():
            obj_node = self._create_grouped_object_node(
                target,
                sources,
                handler,
                toolchain,
                effective_for(group_env, (handler, toolchain)),
                group_env,
            )
            target.intermediate_nodes.append(obj_node)
            trace(
                "resolve",
                "    %d %s sources -> %s (grouped)",
                len(sources),
                handler.language,
                obj_node.path,
            )

        # For use by output creation
        if auxiliary_inputs:
            target._builder_data["auxiliary_inputs"] = auxiliary_inputs

        # MSVC's /Yc object is linked by every target using its header. The
        # step making a header that is not linked waits for what this
        # target's compiles wait for, since it compiles what they include.
        pch_steps: list[FileNode] = []
        for pch in pchs.values():
            if pch.link_object is not None:
                if pch.link_object not in target.intermediate_nodes:
                    target.intermediate_nodes.append(pch.link_object)
            elif pch.owner is target:
                pch_steps.append(pch.compile_node)
        self._order_compiles_after_dependency_outputs(target, pch_steps)
        if pch_steps:
            target._apply_dependencies(pch_steps)

        trace("resolve", "  Creating output for type: %s", target.target_type)
        if target.target_type == "static_library":
            self._create_static_library_output(target, env)
        elif target.target_type == "shared_library":
            self._create_shared_library_output(target, env)
        elif target.target_type == "program":
            self._create_program_output(target, env)
        elif target.target_type == "object":
            # Object-only targets: output_nodes are the object files
            target.output_nodes = list(target.intermediate_nodes)

        if target.anonymous and target.output_nodes:
            # Labelled by what it builds, as an anonymous command is.
            target.name = output_label(env, target.output_nodes[0].path)

        if target.output_nodes:
            trace("resolve", "  Output: %s", [str(n.path) for n in target.output_nodes])

    def _compute_requirements(
        self,
        target: Target,
        env: Environment,
        tool_name: str | None = None,
        compiling_toolchain: Toolchain | None = None,
    ) -> EffectiveRequirements:
        """Effective compile requirements for a source of *target* that
        *tool_name* compiles under *env*, on *compiling_toolchain*.

        The target's own requirements and its dependencies' are the same
        whichever environment and tool a given source compiles with; only
        the environment layer differs (see ``add_sources(..., env=...)``).
        """
        effective = compute_effective_requirements(
            target, env, for_compilation=True, tool_name=tool_name
        )

        # Target-type compile flags (e.g. -fPIC for shared libs on Linux),
        # from the toolchain compiling this source: its own form of them
        # (nvcc's -Xcompiler=-fPIC, ifx's -fPIE), never another's.
        toolchain = compiling_toolchain or env._toolchain
        if target.target_type is not None and toolchain is not None:
            for flag in toolchain.get_compile_flags_for_target_type(
                str(target.target_type), env=env, pic=target.get_option("pic")
            ):
                if flag not in effective.compile_flags:
                    effective.compile_flags.append(flag)
        if effective.system_includes and toolchain is not None:
            for flag in toolchain.system_include_flags():
                if flag not in effective.compile_flags:
                    effective.compile_flags.append(flag)

        return effective

    def resolve_pending(self, target: Target) -> None:
        """No-op: resolve() adopted them, before creating the object nodes."""

    def _adopt_pending_sources(self, target: Target) -> None:
        """Turn Targets passed in ``sources=`` into ordinary source nodes.

        ``sources=[gen]`` means "the files that target builds", the way a
        path names a file. Without this they stayed pending and only ordered
        the build, so a generated source was never compiled and the link
        quietly lacked it.
        """
        if not target._pending_sources:
            return
        pending = target._pending_sources
        target._pending_sources = None
        existing = {s.path for s in target._sources if isinstance(s, FileNode)}
        for source in pending:
            for node in getattr(source, "output_nodes", ()):
                if isinstance(node, FileNode) and node.path not in existing:
                    existing.add(node.path)
                    target._sources.append(node)

    # -------------------------------------------------------------------------
    # Object node creation (compilation step)
    # -------------------------------------------------------------------------

    def _get_source_handler(
        self, source: Path, env: Environment
    ) -> SourceHandler | None:
        """Get source handler from any of the environment's toolchains."""
        found = self._get_source_handler_with_toolchain(source, env)
        return found[0] if found else None

    def _get_source_handler_with_toolchain(
        self, source: Path, env: Environment
    ) -> tuple[SourceHandler, Toolchain] | None:
        """Get (handler, owning toolchain) for a source, or None.

        A toolchain that claims the suffix but whose tool is missing from the
        environment doesn't count; _unhandled_source_error() reports that
        case, rather than a warning that scrolls past on the way to a build
        with no rule for the file.
        """
        for toolchain in env.toolchains:
            handler = toolchain.get_source_handler(source.suffix)
            if handler is not None and env.has_tool(handler.tool_name):
                # The compiler's own toolchain, when it's another one that
                # handles the source too: Swift inherits C++ handlers, but
                # beside clang, clang's cxx compiles the .cpp, and its
                # objects need what clang's do.
                owner = env.toolchain_for(handler.tool_name) or toolchain
                if owner is not toolchain:
                    own = owner.get_source_handler(source.suffix)
                    if own is not None and own.tool_name == handler.tool_name:
                        return own, owner
                return handler, toolchain
        return None

    def _get_auxiliary_input_handler(
        self, source: Path, env: Environment
    ) -> AuxiliaryInputHandler | None:
        """Get auxiliary input handler from any of the environment's toolchains."""
        for toolchain in env.toolchains:
            handler = toolchain.get_auxiliary_input_handler(source.suffix)
            if handler is not None:
                return handler
        return None

    def _get_object_path(self, target: Target, source: Path, env: Environment) -> Path:
        """Generate target-specific output path for an object file.

        Format:
        ``<build_dir>/obj.<target><.kind>/<relative_dir>/<name>.<src_ext><obj_ext>``
        (see :func:`object_dir_name`).
        """
        build_dir = target.build_dir
        obj_dir = build_dir / object_dir_name(target)

        handler = self._get_source_handler(source, env)
        if handler:
            obj_suffix = handler.object_suffix
        else:
            toolchain = env._toolchain
            obj_suffix = toolchain.get_object_suffix() if toolchain else ".o"

        obj_name = source.name + obj_suffix
        rel_dir = target.path_resolver.normalize_source_path(source.parent)
        # A generated source's canonical path carries the build_dir prefix;
        # its object belongs beside a source-tree file's, so strip it.
        bd_parts = target.path_resolver.build_dir.parts
        if bd_parts and rel_dir.parts[: len(bd_parts)] == bd_parts:
            remainder = rel_dir.parts[len(bd_parts) :]
            rel_dir = Path(*remainder) if remainder else Path()
        return obj_dir.joinpath(*object_subdir(rel_dir)) / obj_name

    def _object_node(self, target: Target, obj_path: Path) -> FileNode:
        """The node for *obj_path*, refusing a second producer.

        Node deduplication maps a path to one node, so two targets compiling
        into one object path would merge silently: the second compile
        replaces the first and both link the result (issue #197). Two targets
        that compile a source *identically* share the object node through
        ``_object_cache`` and never reach here, so an object already produced
        by another target is a genuine collision.
        """
        node = self.project._node(obj_path)
        producer = (node._build_info or {}).get("producer")
        if producer is not None and producer is not target:
            raise OutputCollisionError(producer, target, obj_path, intermediate=True)
        return node

    def _resolve_depfile(
        self, depfile_spec: TargetPath | None, target_path: Path
    ) -> PathToken | None:
        """Resolve depfile specification to a concrete PathToken."""
        if depfile_spec is None:
            return None
        return PathToken(
            prefix=depfile_spec.prefix,
            path=str(target_path),
            path_type="build",
            suffix=depfile_spec.suffix,
        )

    def _create_object_node(
        self,
        target: Target,
        source: FileNode,
        effective: EffectiveRequirements,
        env: Environment,
        pch: PrecompiledHeaderBuild | None = None,
    ) -> FileNode | None:
        """Create object file node with effective requirements in build_info.

        Implements object caching: if the same source is compiled by the same
        compiler command with the same effective requirements, the same object
        node is reused. *pch* is the precompiled header it compiles with.
        """
        found = self._get_source_handler_with_toolchain(source.path, env)
        if found is None:
            if _is_linker_passthrough(source.path):
                # A prebuilt object, library or linker script: not compiled,
                # but a legitimate input to the link step.
                return source
            raise _unhandled_source_error(target, source.path, env)
        handler, toolchain = found

        tool_name = handler.tool_name
        language = handler.language
        deps_style = handler.deps_style
        command_var = handler.command_var

        # Two targets share one object only when the compile is genuinely the
        # same. The environment is part of that: effective requirements
        # deliberately exclude env.<tool>.flags (they'd leak across languages
        # in a mixed target), so an env carrying -arch, a -D, or any other
        # per-target flag is invisible here. Keying on the environment itself
        # — Environment hashes by identity — keeps a universal build from
        # silently linking one architecture's objects into the other's binary.
        tool_cmd = str(getattr(getattr(env, tool_name, None), "cmd", tool_name))
        effective_hash = effective.as_hashable_tuple()
        pch_path = pch.pch.path if pch is not None else None
        cache_key = (source.path.resolve(), tool_cmd, effective_hash, env, pch_path)

        if cache_key in self._object_cache:
            return self._object_cache[cache_key]

        obj_path = self._get_object_path(target, source.path, env)
        obj_node = self._object_node(target, obj_path)
        obj_node.add_inputs([source])

        depfile = self._resolve_depfile(handler.depfile, obj_path)

        _propagate_declared_deps(source, obj_node)

        # Compile commands use the base context so compile_commands.json
        # stays clang-compatible (-I/-D) regardless of the actual compiler.
        # Only linking needs the toolchain-specific context (MSVC library
        # naming); see _setup_link_node.
        context = CompileLinkContext.from_effective_requirements(
            effective,
            mode="compile",
            tool_name=tool_name,
            env=env,
        )

        obj_node._build_info = {
            "tool": tool_name,
            "command_var": command_var,
            "language": language,
            "sources": [source],
            "depfile": depfile,
            "deps_style": deps_style,
            "context": context,
            "env": env,
            "producer": target,
            "toolchain": toolchain,
        }
        if pch is not None:
            obj_node._build_info["extra_command_flags"] = list(pch.use_flags)
            obj_node._build_info["database_flags"] = list(pch.database_flags)
            obj_node.depends(pch.pch)

        self._object_cache[cache_key] = obj_node

        self._source_obj_by_language.setdefault(language, []).append(
            (source.path, obj_node)
        )

        env.register_node(obj_node)
        return obj_node

    def _create_grouped_object_node(
        self,
        target: Target,
        sources: list[FileNode],
        handler: SourceHandler,
        toolchain: Toolchain,
        effective: EffectiveRequirements,
        env: Environment,
    ) -> FileNode:
        """Create ONE object node compiling all `sources` together.

        Whole-module compilation (SourceHandler.group_sources): the command
        template sees every source (bare SourcePath() renders them all, the
        same mechanism link nodes use), and produces a single object named
        after the target. The owning toolchain's setup_group_node() hook can
        add per-node template vars, extra outputs, or implicit deps.
        """
        tool_name = handler.tool_name

        tool_cmd = str(getattr(getattr(env, tool_name, None), "cmd", tool_name))
        effective_hash = effective.as_hashable_tuple()
        source_key = tuple(sorted(str(s.path.resolve()) for s in sources))
        # Unlike per-source objects, grouped nodes are NOT shared between
        # targets: the node carries target identity (module name, output
        # path). The key only guards against double-resolving one target.
        cache_key = (target.qualified_name, source_key, tool_cmd, effective_hash, env)
        cached = self._grouped_object_cache.get(cache_key)
        if cached is not None:
            return cached

        obj_dir = target.build_dir / object_dir_name(target)
        obj_path = obj_dir / f"{target.name}{handler.object_suffix}"
        obj_node = self._object_node(target, obj_path)
        obj_node.add_inputs(list(sources))

        depfile = self._resolve_depfile(handler.depfile, obj_path)

        for source in sources:
            _propagate_declared_deps(source, obj_node)

        context = CompileLinkContext.from_effective_requirements(
            effective,
            mode="compile",
            tool_name=tool_name,
            env=env,
        )

        obj_node._build_info = {
            "tool": tool_name,
            "command_var": handler.command_var,
            "language": handler.language,
            "sources": list(sources),
            "depfile": depfile,
            "deps_style": handler.deps_style,
            "context": context,
            "env": env,
            "producer": target,
            "toolchain": toolchain,
        }

        toolchain.setup_group_node(obj_node, target, env)

        self._grouped_object_cache[cache_key] = obj_node
        for source in sources:
            self._source_obj_by_language.setdefault(handler.language, []).append(
                (source.path, obj_node)
            )

        env.register_node(obj_node)
        return obj_node

    # -------------------------------------------------------------------------
    # Output node creation (link step)
    # -------------------------------------------------------------------------

    @staticmethod
    def _apply_output_naming(
        target: Target,
        env: Environment,
        target_type: str,
    ) -> str:
        """Compute the output filename for a target.

        Puts the prefix and suffix around the base name (output_name or
        target.name), like CMake's OUTPUT_NAME / PREFIX / SUFFIX, unless
        ``output_filename`` names the file outright. A directory in the base
        name stays in front: ``lib/foo`` becomes ``lib/libfoo.so``. The prefix
        is text before the file's own name, so a directory in it nests
        below the base name's.

        Default prefix/suffix come from the toolchain, which decides what a
        name looks like for the platform being built for (Emscripten →
        ".js", mingw → "foo.dll" but "libfoo.a"). Use
        output_prefix/output_suffix to override (set to "" to suppress).

        Args:
            target: Target to compute name for.
            env: Environment with toolchain.
            target_type: One of "static_library", "shared_library", "program".

        Returns:
            Output filename relative to the target's output directory, which
            may include subdirectories.
        """
        if target.output_filename is not None:
            conflicting = [
                attr
                for attr in ("output_name", "output_prefix", "output_suffix")
                if getattr(target, attr) is not None
            ]
            if conflicting:
                raise PconsError(
                    f"Target '{target.name}': output_filename names the file "
                    f"exactly, so it cannot be combined with "
                    f"{' and '.join(conflicting)}. Drop "
                    f"{'them' if len(conflicting) > 1 else 'it'}, or build the "
                    f"name from the parts instead.",
                    location=target.defined_at,
                )
            return target.output_filename

        base_name = target.output_name or target.name
        toolchain = env._toolchain

        if toolchain:
            default_prefix = toolchain.get_output_prefix(target_type, env.target)
            default_suffix = toolchain.get_output_suffix(target_type, env.target)
        else:
            plat = env.target
            if target_type == "static_library":
                default_prefix, default_suffix = (
                    plat.static_lib_prefix,
                    plat.static_lib_suffix,
                )
            elif target_type == "shared_library":
                default_prefix, default_suffix = (
                    plat.shared_lib_prefix,
                    plat.shared_lib_suffix,
                )
            else:
                default_prefix, default_suffix = "", plat.exe_suffix

        prefix = (
            target.output_prefix if target.output_prefix is not None else default_prefix
        )
        suffix = (
            target.output_suffix if target.output_suffix is not None else default_suffix
        )

        return affix_filename(base_name, prefix, suffix)

    def _output_path(
        self, target: Target, env: Environment, filename: str, target_type: str
    ) -> Path:
        """Where *filename* lands: the target's build dir, plus the kind's directory."""
        directory = env.output_directory_for(target_type)
        base = target.build_dir / directory if directory else target.build_dir
        return base / target.path_resolver.normalize_target_path(filename)

    def _create_static_library_output(self, target: Target, env: Environment) -> None:
        """Create static library output node."""
        if not target.intermediate_nodes:
            logger.warning(
                "Target '%s' has no sources - no output will be generated",
                target.name,
            )
            return
        lib_name = self._apply_output_naming(target, env, "static_library")
        lib_path = self._output_path(target, env, lib_name, "static_library")

        lib_node = self.project._node(lib_path)
        lib_node.add_inputs(target.intermediate_nodes)

        archiver_tool = "ar"
        if toolchain := env._toolchain:
            archiver_tool = toolchain.get_archiver_tool_name()

        # Static libraries use ar (or lib.exe) which only takes object files.
        # No link context: -L, -l, -framework flags belong on consumers
        # (Programs/SharedLibraries), not on the archiver command.
        lib_node._build_info = {
            "tool": archiver_tool,
            "command_var": "libcmd",
            "sources": target.intermediate_nodes,
            "env": env,
        }

        target.output_nodes.append(lib_node)
        env.register_node(lib_node)

    def _create_shared_library_output(self, target: Target, env: Environment) -> None:
        """Create shared library output node."""
        if not target.intermediate_nodes:
            logger.warning(
                "Target '%s' has no sources - no output will be generated",
                target.name,
            )
            return

        lib_name = self._apply_output_naming(target, env, "shared_library")
        lib_path = self._output_path(target, env, lib_name, "shared_library")

        lib_node = self.project._node(lib_path)
        lib_node.add_inputs(target.intermediate_nodes)
        info = self._setup_link_node(target, env, lib_node, "sharedcmd")

        # Whether this link writes an import library is the toolchain's answer
        # for the platform it builds for, not the host's: an MSVC-compatible
        # link writes one wherever it runs, and a GNU-style one writes none
        # even when it targets Windows (ld links a DLL directly).
        toolchain = env._toolchain
        import_name = (
            toolchain.get_import_library_name(lib_name, env.target)
            if toolchain is not None
            else None
        )
        if import_name is not None:
            # The link names its outputs by index (/OUT: and /IMPLIB:), so
            # the DLL is declared as one even when it's the only one.
            outputs: dict[str, OutputInfo] = {
                "primary": {"path": lib_path, "suffix": lib_path.suffix}
            }
            info["outputs"] = outputs
            if declares_import_library(target):
                # An import library is an archive, so archive_directory places
                # it, the way CMake does. Unset, it follows its DLL rather
                # than falling back to the build-dir root.
                archive_directory = env.output_directory_for("static_library")
                import_lib_path = self._output_path(
                    target,
                    env,
                    import_name,
                    "static_library"
                    if archive_directory is not None
                    else "shared_library",
                )
                outputs["import_lib"] = {
                    "path": import_lib_path,
                    "suffix": import_lib_path.suffix,
                }
                # link.exe leaves an import library alone when the DLL's
                # exports haven't changed, so it can stay older than the
                # objects for good; without restat ninja would relink the DLL
                # every build (and fail while a process has it loaded).
                info["restat"] = True
            else:
                info["link_refusal"] = (
                    "a DLL with no import library (import_library=False)"
                )

        target.output_nodes.append(lib_node)
        env.register_node(lib_node)

    def _create_program_output(self, target: Target, env: Environment) -> None:
        """Create program output node."""
        if not target.intermediate_nodes:
            logger.warning(
                "Target '%s' has no sources - no output will be generated",
                target.name,
            )
            return

        prog_name = self._apply_output_naming(target, env, "program")
        prog_path = self._output_path(target, env, prog_name, "program")

        prog_node = self.project._node(prog_path)
        prog_node.add_inputs(target.intermediate_nodes)
        info = self._setup_link_node(target, env, prog_node, "progcmd")

        # Generic multi-output support for Program builders.
        from pcons.core.builder import MultiOutputBuilder

        toolchain = env._toolchain
        if toolchain and "link" in toolchain.tools:
            link_tool = toolchain.tools["link"]
            program_builder = link_tool.builders().get("Program")
            if (
                isinstance(program_builder, MultiOutputBuilder)
                and len(program_builder.outputs) > 1
            ):
                outputs_dict: dict[str, OutputInfo] = {
                    "primary": OutputInfo(path=prog_path, suffix=prog_path.suffix),
                }
                for spec in program_builder.outputs[1:]:
                    secondary_path = prog_path.with_suffix(spec.suffix)
                    outputs_dict[spec.name] = OutputInfo(
                        path=secondary_path,
                        suffix=spec.suffix,
                        implicit=spec.implicit,
                    )
                    sec_node = self.project._node(secondary_path)
                    sec_node._build_info = {
                        "primary_node": prog_node,
                        "output_name": spec.name,
                    }
                    target.output_nodes.append(sec_node)
                info["outputs"] = outputs_dict

        target.output_nodes.append(prog_node)
        env.register_node(prog_node)

    # -------------------------------------------------------------------------
    # Link helpers
    # -------------------------------------------------------------------------

    def _setup_link_node(
        self,
        target: Target,
        env: Environment,
        output_node: FileNode,
        command_var: str,
    ) -> BuildInfo:
        """Give a shared library or program output node its dependencies,
        auxiliary inputs, link context and build info, and return the
        build info for the caller to extend."""
        builder_data = getattr(target, "_builder_data", {}) or {}
        auxiliary_inputs = builder_data.get("auxiliary_inputs", [])
        auxiliary_input_paths = {node.path for node, _, _ in auxiliary_inputs}

        dep_libs = [
            d
            for d in self._collect_dependency_outputs(target)
            if _is_link_input(d.path) and d.path not in auxiliary_input_paths
        ]
        link_archives = self._arranged_archives(target, env, dep_libs)
        if link_archives is None:
            output_node.add_inputs(dep_libs)
        else:
            # The archives are on the command line through LINK_ARCHIVES
            # instead; the link still waits for them.
            output_node.depends(dep_libs)

        # Whatever else the link must wait for without it being on the
        # command line: see _dependency_wait_outputs.
        _, link_waits = self._dependency_wait_outputs(target)
        output_node.depends(link_waits)

        if auxiliary_inputs:
            linker_input_nodes = [node for node, _, _ in auxiliary_inputs]
            output_node.implicit_deps.extend(linker_input_nodes)

        effective_link = compute_effective_requirements(
            target, env, for_compilation=False
        )

        link_flags = list(effective_link.link_flags)
        seen_handlers: set[str] = set()
        for _, flag, handler in auxiliary_inputs:
            link_flags.append(flag)
            if handler.extra_flags and handler.suffix not in seen_handlers:
                link_flags.extend(handler.extra_flags)
                seen_handlers.add(handler.suffix)

        objects, declared = _link_contents(target)
        # The languages a driver is chosen from, the toolchains of this
        # environment that compiled them, and every toolchain whose objects
        # the link pulls in, with their languages, for what they need.
        langs: set[str] = set(declared) | target.required_languages
        compiled_by: dict[str, Toolchain] = {}
        # (toolchain, the environment it compiled in) -> languages
        compilers: dict[tuple[Toolchain, Environment], set[str]] = {}
        for node in objects:
            bi = getattr(node, "_build_info", None) or {}
            lang = bi.get("language")
            if not lang:
                continue
            langs.add(lang)
            toolchain = bi.get("toolchain")
            if toolchain is not None:
                compiled_in = bi.get("env") or env
                compilers.setdefault((toolchain, compiled_in), set()).add(lang)
                if toolchain in env.toolchains:
                    compiled_by.setdefault(lang, toolchain)

        driver = _link_driver(target, env, langs, compiled_by)
        link_language, linker, linker_cmd = (
            driver.language,
            driver.toolchain,
            driver.cmd,
        )
        # An imported library's declared languages need what that language's
        # toolchain here says, else what the linking toolchain knows of it
        # (gfortran knows the C++ runtime).
        for lang in sorted(
            declared - {lang for ls in compilers.values() for lang in ls}
        ):
            toolchain = next(
                (tc for tc in env.toolchains if _compiles(tc, lang)), linker
            )
            if toolchain is not None:
                compilers.setdefault((toolchain, env), set()).add(lang)
        owner = env.toolchain_for("link")
        link_base_flags = (
            env.flags_realized_by("link", linker)
            if linker is not None and linker is not owner and env.has_tool("link")
            else None
        )

        # What the objects need from this link, which the linking
        # toolchain writes its own way (see LinkNeeds), and who needs each,
        # for explain.
        needs = LinkNeeds(relative_rpaths=_build_library_dirs(target, output_node))
        need_rows = [
            (row, "this build's shared libraries") for row in _need_rows(needs)
        ]
        for (toolchain, compiled_in), languages in compilers.items():
            need = toolchain.link_needs(target, languages, link_language, compiled_in)
            needs = needs | need
            who = f"{toolchain.name} ({', '.join(sorted(languages))})"
            if compiled_in is not env:
                who += f", env {compiled_in.name or '?'}"
            need_rows.extend((row, who) for row in _need_rows(need))
        effective_link.link_libs = [*effective_link.link_libs, *needs.libs]
        effective_link.link_dirs = [
            *effective_link.link_dirs,
            *(Path(d) for d in needs.libdirs),
        ]
        effective_link.frameworks = [*effective_link.frameworks, *needs.frameworks]
        effective_link.framework_dirs = [
            *effective_link.framework_dirs,
            *(Path(d) for d in needs.framework_dirs),
        ]
        # The program that links: the driver chosen above, else the
        # environment's own link command.
        link_program = linker_cmd or (
            env.link.get("cmd") if env.has_tool("link") else None
        )
        if linker is not None:
            base = link_base_flags
            if base is None and env.has_tool("link"):
                base = env.link.get("flags")
            chosen = [*(base or ()), *link_flags]
            link_flags += linker.realize_link_needs(
                needs,
                target,
                chosen,
                driver=str(link_program) if link_program else None,
            )

        effective_link.link_flags = link_flags
        context_class = (
            linker.compile_link_context_class()
            if linker is not None
            else CompileLinkContext
        )
        context = context_class.from_effective_requirements(
            effective_link,
            mode="link",
            language=link_language,
            env=env,
            target=target,
            output_name=output_node.path.name,
            linker=linker,
            linker_cmd=linker_cmd,
            link_base_flags=link_base_flags,
        )

        info: BuildInfo = {
            "tool": "link",
            "command_var": command_var,
            "language": link_language,
            "sources": target.intermediate_nodes,
            "context": context,
            "env": env,
        }
        # Explained when there was a choice to make, or the link adds
        # something the objects asked for.
        if need_rows or len(langs) > 1 or target.link_language is not None:
            program = Path(str(link_program or "?"))
            driver_name = program.stem + program.suffix.lower()
            info["explanation"] = (
                f"link: {driver_name}  ({driver.reason})",
                list(dict.fromkeys(need_rows)),
            )
        if link_archives is not None:
            info["vars"] = {"LINK_ARCHIVES": link_archives}
        output_node._build_info = info
        return info

    def _arranged_archives(
        self, target: Target, env: Environment, dep_libs: list[FileNode]
    ) -> list[FlagToken] | None:
        """The link inputs from *target*'s dependencies as the linker wants
        them, or None when they can go on the command line as they are.

        A static library with the ``whole_archive`` option is linked whole,
        each of its objects whether referenced or not, in the form the
        toolchain gives (``-force_load``, ``--whole-archive``,
        ``/WHOLEARCHIVE``).

        Static libraries may depend on each other (see LINKABLE_IN_A_CYCLE);
        a linker that resolves symbols in one pass needs such archives in a
        group. One group spans from the first cycle member to the last, in
        the order the libraries already have. Nesting groups is not allowed,
        and a group is never wrong, so the libraries between them are simply
        included. What the group looks like is the toolchain's to say.
        """
        toolchain = env._toolchain
        if toolchain is None:
            return None
        closure = target.transitive_link_dependencies()
        whole: set[int] = set()
        for dep in closure:
            if not dep.get_option("whole_archive"):
                continue
            if dep.target_type != "static_library":
                raise PconsValueError(
                    f"'{dep.name}' sets whole_archive, which only a static "
                    f"library takes, but it is a {dep.target_type}."
                )
            whole.update(id(node) for node in dep.output_nodes)
        cyclic = {
            id(node)
            for members in strongly_connected_components(
                closure, lambda t: t.linked_targets()
            )
            if len(members) > 1
            for member in members
            for node in member.output_nodes
        }

        def tokens(nodes: list[FileNode]) -> list[FlagToken]:
            result: list[FlagToken] = []
            for node in nodes:
                token = PathToken(path=node.path, path_type="project")
                if id(node) not in whole:
                    result.append(token)
                    continue
                wrapped = toolchain.whole_archive_tokens(token, env=env)
                if wrapped is None:
                    raise PconsValueError(
                        f"{toolchain.name} has no way to link the whole of "
                        f"{node.path.name} (whole_archive)."
                    )
                result.extend(wrapped)
            return result

        span = [i for i, node in enumerate(dep_libs) if id(node) in cyclic]
        if len(span) >= 2:
            first, last = span[0], span[-1]
            group = toolchain.link_group_tokens(
                tokens(dep_libs[first : last + 1]), env=env
            )
            if group is not None:
                return [
                    *tokens(dep_libs[:first]),
                    *group,
                    *tokens(dep_libs[last + 1 :]),
                ]
        if any(id(node) in whole for node in dep_libs):
            return tokens(dep_libs)
        return None

    def _order_compiles_after_dependency_outputs(
        self, target: Target, extra: Sequence[FileNode] = ()
    ) -> None:
        """Order every compile in *target* after the non-link outputs its
        dependencies produce or wait for -- a generated header, say.

        The file has to exist before anything that might include it compiles,
        and before the first build nothing knows which sources do; see
        FileNode.wait_for for how strongly each compile holds on to it.

        How the target itself is put together has no bearing on this, so a
        static library or an object-only target needs it exactly as much as a
        program does -- and gets no link step to hang it off.
        """
        compile_waits, _ = self._dependency_wait_outputs(target)
        if not compile_waits:
            return
        for node in [*target.intermediate_nodes, *extra]:
            node.wait_for(compile_waits)

    def _dependency_wait_outputs(self, target: Target) -> tuple[list[Node], list[Node]]:
        """What *target* waits for beyond its link inputs, as (what the
        compiles wait for, what the link waits for).

        Both start from the link closure's own outputs that are not link
        inputs (a generated header a linked Command target produces beside
        its library, say). The compiles also wait for what the linked
        targets wait for themselves -- the generator behind a library's
        public headers reaches the library's consumers this way -- except a
        link-like file among those (a library built by a depends() target,
        like cargo's), which concerns only the link step: a compile waiting
        for it would just serialize the build, and the link step needs it to
        relink when it changes.
        """
        closure_aux: list[Node] = [
            node
            for node in self._collect_dependency_outputs(target)
            if not _is_link_input(node.path)
        ]
        compile_waits = list(closure_aux)
        link_waits = list(closure_aux)
        for node in target.inherited_dependency_outputs():
            if isinstance(node, FileNode) and _is_link_input(node.path):
                link_waits.append(node)
            else:
                compile_waits.append(node)
        return compile_waits, link_waits

    def _collect_dependency_outputs(self, target: Target) -> list[FileNode]:
        """Collect output nodes from all dependencies.

        A SharedLibrary that produced an import library contributes that
        (foo.lib) rather than the DLL, since that is what its linker links
        against. Whether it produced one is what the link declared, so a
        cross build reads the same as a native one.

        transitive_link_dependencies() lists dependencies before dependents. Static
        linkers (GNU ld) resolve symbols left-to-right and need the reverse:
        a library must precede the libraries it depends on, so we reverse here.
        """
        result: list[FileNode] = []
        for dep in reversed(target.transitive_link_dependencies()):
            for node in dep.output_nodes:
                if dep.target_type == "shared_library":
                    build_info = getattr(node, "_build_info", {})
                    outputs = build_info.get("outputs", {})
                    refusal = build_info.get("link_refusal")
                    if refusal:
                        raise PconsValueError(
                            f"{target.name} links {dep.name}, {refusal}, "
                            f"which nothing can link against."
                        )
                    import_lib_info = outputs.get("import_lib")
                    if import_lib_info and "path" in import_lib_info:
                        import_lib_path = import_lib_info["path"]
                        result.append(self.project._node(import_lib_path))
                        continue
                result.append(node)
        return result

    # -------------------------------------------------------------------------
    # Language detection
    # -------------------------------------------------------------------------

    def _determine_language(self, target: Target, env: Environment) -> str | None:
        """Determine the primary language for a target based on its sources.

        Uses toolchains to determine language in a tool-agnostic way.
        """
        languages: set[str] = set()

        for source in target.sources:
            if isinstance(source, FileNode):
                for toolchain in env.toolchains:
                    handler = toolchain.get_source_handler(source.path.suffix)
                    if handler:
                        languages.add(handler.language)
                        break

        if not languages:
            return None
        return max(sorted(languages), key=link_language_rank)
