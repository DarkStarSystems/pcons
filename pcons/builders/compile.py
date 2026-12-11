# SPDX-License-Identifier: MIT
"""Compile/link builders for programs and libraries.

This module provides builders for compiled targets:
- Program: Create executable programs
- StaticLibrary: Create static libraries (.a, .lib)
- SharedLibrary: Create shared libraries (.so, .dylib, .dll)
- ObjectLibrary: Compile sources without linking
- Object: Compile one source to one object file
- HeaderOnlyLibrary: Interface library with no sources
- Command: Custom command builder
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pcons.core.builder_registry import builder
from pcons.core.errors import PconsTypeError
from pcons.core.node import Node
from pcons.core.resolver import NoOpFactory
from pcons.core.target import Target
from pcons.tools.compile_link import CompileLinkFactory
from pcons.util.source_location import get_caller_location

if TYPE_CHECKING:
    from pcons.core.environment import CommandSources, CommandTargets, Environment
    from pcons.core.project import Project
    from pcons.util.source_location import SourceLocation


@builder(
    "Program",
    target_type="program",
    requires_env=True,
    factory_class=CompileLinkFactory,
)
class ProgramBuilder:
    """Create a program (executable) target."""

    @staticmethod
    def create_target(
        project: Project,
        name: str,
        env: Environment,
        sources: Sequence[str | Path | Node | Target] | None = None,
        depends: Sequence[Target | Node | Path | str] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create a Program target.

        Args:
            project: The project to add the target to.
            name: Target name (e.g., "myapp").
            env: Environment to use for building.
            sources: Source files for the program.
            depends: Extra implicit dependencies — files or targets that must
                be up to date before any of this target's build steps run,
                without being passed to the compiler or linker. Use it for a
                generated header no scanner can see yet.
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target configured as a program.

        Raises:
            TypeError: If name is not a string or sources is not a list.
        """
        _validate_builder_name(name, "Program")
        target = Target(
            name,
            target_type="program",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
        )
        target._builder_name = "Program"

        if sources:
            target.add_sources(sources)
        if depends:
            target.depends(*depends)

        return target


@builder(
    "StaticLibrary",
    target_type="static_library",
    requires_env=True,
    factory_class=CompileLinkFactory,
)
class StaticLibraryBuilder:
    """Create a static library target."""

    @staticmethod
    def create_target(
        project: Project,
        name: str,
        env: Environment,
        sources: Sequence[str | Path | Node | Target] | None = None,
        depends: Sequence[Target | Node | Path | str] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create a StaticLibrary target.

        Args:
            project: The project to add the target to.
            name: Target name (e.g., "mylib").
            env: Environment to use for building.
            sources: Source files for the library.
            depends: Extra implicit dependencies (see Program).
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target configured as a static library.

        Raises:
            TypeError: If name is not a string or sources is not a list.
        """
        _validate_builder_name(name, "StaticLibrary")
        target = Target(
            name,
            target_type="static_library",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
        )
        target._builder_name = "StaticLibrary"

        if sources:
            target.add_sources(sources)
        if depends:
            target.depends(*depends)

        return target


@builder(
    "SharedLibrary",
    target_type="shared_library",
    requires_env=True,
    factory_class=CompileLinkFactory,
)
class SharedLibraryBuilder:
    """Create a shared library target."""

    @staticmethod
    def create_target(
        project: Project,
        name: str,
        env: Environment,
        sources: Sequence[str | Path | Node | Target] | None = None,
        depends: Sequence[Target | Node | Path | str] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create a SharedLibrary target.

        Args:
            project: The project to add the target to.
            name: Target name (e.g., "mylib").
            env: Environment to use for building.
            sources: Source files for the library.
            depends: Extra implicit dependencies (see Program).
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target configured as a shared library.

        Raises:
            TypeError: If name is not a string or sources is not a list.
        """
        _validate_builder_name(name, "SharedLibrary")
        target = Target(
            name,
            target_type="shared_library",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
        )
        target._builder_name = "SharedLibrary"

        if sources:
            target.add_sources(sources)
        if depends:
            target.depends(*depends)

        return target


@builder(
    "ObjectLibrary",
    target_type="object",
    requires_env=True,
    factory_class=CompileLinkFactory,
)
class ObjectLibraryBuilder:
    """Create an object library target (compiles but doesn't link)."""

    @staticmethod
    def create_target(
        project: Project,
        name: str,
        env: Environment,
        sources: Sequence[str | Path | Node | Target] | None = None,
        depends: Sequence[Target | Node | Path | str] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create an ObjectLibrary target.

        Args:
            project: The project to add the target to.
            name: Target name.
            env: Environment to use for building.
            sources: Source files to compile.
            depends: Extra implicit dependencies (see Program).
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target configured as an object library.

        Raises:
            TypeError: If name is not a string or sources is not a list.
        """
        _validate_builder_name(name, "ObjectLibrary")
        target = Target(
            name,
            target_type="object",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
        )
        target._builder_name = "ObjectLibrary"

        if sources:
            target.add_sources(sources)
        if depends:
            target.depends(*depends)

        return target


@builder(
    "Object",
    target_type="object",
    requires_env=True,
    factory_class=CompileLinkFactory,
)
class ObjectBuilder:
    """Compile one source to an object file."""

    @staticmethod
    def create_target(
        project: Project,
        env: Environment,
        source: str | Path | Node | Target,
        *,
        name: str | None = None,
        depends: Sequence[Target | Node | Path | str] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create an Object target.

        The source compiles as an ObjectLibrary's do: with the compiler
        *env* has for its suffix, the target's usage requirements and its
        dependencies'. The target is an object library with one source and
        an optional name.

        Args:
            project: The project to add the target to.
            env: Environment to compile with.
            source: The source file to compile. For several, use
                ObjectLibrary.
            name: Optional name for the target, to refer to it by name. As
                an ObjectLibrary's name does, it names the directory the
                object goes in, ``obj.<name>.object/``; without one the
                object goes in ``obj.object/``.
            depends: Extra implicit dependencies (see Program).
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target whose output is the object file.

        Raises:
            TypeError: If env is not an Environment, source is a list, or
                name is not a string.
        """
        from pcons.core.environment import Environment as Env

        if not isinstance(env, Env):
            raise PconsTypeError(
                f"Object() first argument must be an Environment, got "
                f"{type(env).__name__}. Use Object(env, source)."
            )
        if isinstance(source, (list, tuple)):
            raise PconsTypeError(
                "Object() compiles one source. For several, use "
                'ObjectLibrary("name", env, sources=[...]).'
            )
        if name is not None:
            _validate_builder_name(name, "Object")
        target = Target(
            name or "object",
            target_type="object",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
            anonymous=name is None,
        )
        target._builder_name = "Object"
        target.add_sources([source])
        if depends:
            target.depends(*depends)
        return target


@builder("HeaderOnlyLibrary", target_type="interface", factory_class=NoOpFactory)
class HeaderOnlyLibraryBuilder:
    """Create a header-only (interface) library target."""

    @staticmethod
    def create_target(
        project: Project,
        name: str,
        env: Environment | None = None,
        *,
        include_dirs: Sequence[str | Path] | None = None,
        defined_at: SourceLocation | None = None,
    ) -> Target:
        """Create a HeaderOnlyLibrary target.

        The signature matches the other builders, ``(name, env, ...)``, so
        the call reads the same. There is no compile step, so *env* only
        says which environment the target belongs to, which is what tells
        two same-named targets apart (``name@env``).

        Args:
            project: The project to add the target to.
            name: Target name (e.g., "my_headers").
            env: The environment the target belongs to, optional.
            include_dirs: Include directories to propagate to dependents.
            defined_at: Source location where this was defined (auto-captured).

        Returns:
            A new Target configured as an interface library.
        """
        target = Target(
            name,
            target_type="interface",
            defined_at=defined_at or get_caller_location(),
            project=project,
            env=env,
        )
        target._builder_name = "HeaderOnlyLibrary"

        if include_dirs:
            for inc_dir in include_dirs:
                target.public.include_dirs.append(Path(inc_dir))

        return target


@builder("Command", target_type="command", requires_env=True)
class CommandBuilder:
    """Create a custom command target.

    This is a convenience wrapper that follows the target-centric API pattern.
    """

    @staticmethod
    def create_target(
        project: Project,
        env: Environment,
        *,
        target: CommandTargets | Callable[[], CommandTargets],
        tool: Target | str | Path | None = None,
        source: CommandSources | Callable[[], CommandSources] | None = None,
        command: str | Sequence[Any] = "",
        name: str | None = None,
        restat: bool = False,
        write_if_different: bool = False,
        cwd: str | Path | None = None,
        launcher: Sequence[str] | None = None,
        env_vars: Mapping[str, str] | None = None,
        worker: Any = None,
        depfile: str | Path | None = None,
        deps_style: str | None = None,
    ) -> Target:
        """Create a Command target.

        This is what ``project.Command(...)`` calls, and what its typing stub
        is generated from, so an argument missing here is an argument a user's
        editor says doesn't exist. It delegates to :meth:`Environment.Command`,
        which holds the documentation and does the work.

        Args:
            project: The project to add the target to.
            env: Environment to use.
            target: Output file(s).
            tool: The program that runs the command, written ``$TOOL``.
            source: Input file(s).
            command: The shell command to run.
            name: Optional name for this target. Give one to refer to it by
                name later: ``get_target()``, ``Default()``, ``pcons build``,
                and ``sub::name@env`` from another build script. It must then
                be unique within its environment and project. Leave it out and
                the target needs no name.
            restat: Re-check the output timestamp after running.
            write_if_different: Restore identically-rewritten outputs.
            cwd: Directory to run the command in.
            launcher: Program to run this command behind, as tokens.
            env_vars: Environment variables for this command alone.
            depfile: The depfile the command writes: a suffix naming it
                after the output, e.g. ".d", or its own path.
            deps_style: How those dependencies arrive, "gcc" or "msvc".

        Returns:
            A new Target configured as a command.
        """
        # Delegate to env.Command which handles all the complexity
        return env.Command(
            target=target,
            tool=tool,
            source=source,
            command=command,
            name=name,
            restat=restat,
            write_if_different=write_if_different,
            cwd=cwd,
            launcher=launcher,
            env_vars=env_vars,
            worker=worker,
            depfile=depfile,
            deps_style=deps_style,
        )


def _validate_builder_name(name: object, builder_name: str) -> None:
    """Validate that a target name is a string.

    Raises:
        TypeError: If name is not a string (e.g., an Environment passed
                  in the wrong position).
    """
    if not isinstance(name, str):
        from pcons.core.environment import Environment as Env

        if isinstance(name, Env):
            raise PconsTypeError(
                f"{builder_name}() first argument must be a name string, "
                f"got an Environment. "
                f'Use {builder_name}("name", env, sources=[...]).'
            )
        raise PconsTypeError(
            f"{builder_name}() first argument must be a name string, "
            f"got {type(name).__name__}."
        )
