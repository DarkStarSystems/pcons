# SPDX-License-Identifier: MIT
"""Toolchain protocol and base implementation.

A Toolchain is a coordinated set of Tools that work together
(e.g., GCC toolchain includes gcc, g++, ar, ld with compatible flags).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, runtime_checkable

from pcons.core.errors import PconsRuntimeError, PconsTypeError, PconsValueError
from pcons.core.paths import affix_filename
from pcons.core.preset import (
    RUNTIME_LINKAGE_GROUP,
    VARIANT_GROUP,
    Preset,
    ToolContribution,
)
from pcons.core.subst import PathToken, TargetPath
from pcons.core.target import register_target_option

register_target_option(
    "build_rpath",
    "False keeps a program or shared library from finding the build's own "
    "shared libraries through an rpath relative to it",
)
register_target_option(
    "pic",
    "False compiles a static or object library without position-independent "
    "code, which Linux, Android and the BSDs otherwise give it so it can go "
    "into a shared library",
)
register_target_option(
    "whole_archive",
    "True links every object of this static library into whatever links it, "
    "including those nothing references: objects that register themselves "
    "from a static constructor (plugins, factories, test cases)",
)
register_target_option(
    "exported_symbols",
    "symbols a shared library or executable exports, as C names (patterns "
    "allowed on macOS and Linux); everything else is hidden, except that on "
    "MSVC a .def file adds to __declspec(dllexport) rather than replacing it",
)
register_target_option(
    "precompile_headers",
    "headers compiled once and included ahead of every C and C++ source: a "
    "list of paths or <system> names, a {language: headers} dict for "
    "different ones per language, or another target whose precompiled "
    "headers to reuse",
)
register_target_option(
    "import_library",
    "False declares no import library for a Windows DLL that exports nothing, "
    "such as a resource-only DLL, for which link.exe writes none; nothing can "
    "link against it",
)


def declares_import_library(target: Target) -> bool:
    """Whether *target*, a shared library, declares an import library where
    its toolchain's link writes one (see the ``import_library`` option)."""
    return target.get_option("import_library") is not False


if TYPE_CHECKING:
    from pcons.configure.platform import Platform
    from pcons.core.environment import Environment
    from pcons.core.subst import FlagToken
    from pcons.core.target import Target
    from pcons.toolchains.build_context import CompileLinkContext
    from pcons.tools.tool import BaseTool, Tool


# =============================================================================
# C++ setting methods (exposed on the cxx tool namespace via Toolchain.tool_setting).
# Realization stays per-toolchain (make_cxx_standard_preset).
# =============================================================================

# The languages a link can be led by, strongest first (Meson's order): a
# program with C or C++ objects links with their driver, which takes the
# Fortran runtime as libraries, as a Fortran driver can't take a C
# compiler's sanitizer or profile runtimes. A Fortran-only program links
# with the Fortran driver. Swift's driver handles the Swift runtime, and
# CUDA links through the host C++ driver.
LINK_LANGUAGES: tuple[str, ...] = (
    "swift",
    "cuda",
    "objcxx",
    "cxx",
    "objc",
    "c",
    "fortran",
)


def link_language_rank(language: str) -> int:
    """How strongly *language* leads a link: higher wins, unknown is 0."""
    if language not in LINK_LANGUAGES:
        return 0
    return len(LINK_LANGUAGES) - LINK_LANGUAGES.index(language)


_CXX_STANDARDS: frozenset[int] = frozenset({11, 14, 17, 20, 23, 26})


def _parse_cxx_standard(standard: int | str) -> int:
    """Normalize ``"c++20"`` / ``"20"`` / ``20`` to the integer ``20``."""
    text = str(standard).strip().lower().removeprefix("c++").removeprefix("gnu++")
    try:
        n = int(text)
    except ValueError:
        raise PconsValueError(
            f"Invalid C++ standard {standard!r}; use e.g. 'c++20' or 20"
        ) from None
    if n not in _CXX_STANDARDS:
        allowed = ", ".join(str(s) for s in sorted(_CXX_STANDARDS))
        raise PconsValueError(
            f"Unsupported C++ standard 'c++{n}'; supported: {allowed}"
        )
    return n


#: The exclusive group of the C++ standard presets: one replaces another.
CXX_STANDARD_GROUP = "cxx_standard"


def _cxx_set_standard(env: Environment, standard: int | str) -> None:
    """``env.cxx.set_standard(...)`` — select the C++ language standard."""
    env._apply_setting("cxx.standard", _parse_cxx_standard(standard))


#: How C++ exceptions can be handled: thrown and caught by C++ code (the
#: default), not at all, or also catching structured exceptions (MSVC's
#: ``/EHa``).
CXX_EXCEPTION_MODES = ("standard", "none", "async")

#: The exclusive group of the C++ exception presets: one replaces another.
CXX_EXCEPTIONS_GROUP = "cxx_exceptions"


def _cxx_set_exceptions(env: Environment, mode: str) -> None:
    """``env.cxx.set_exceptions(...)`` — choose how C++ exceptions are handled."""
    if mode not in CXX_EXCEPTION_MODES:
        raise PconsValueError(
            f"Unknown C++ exception mode {mode!r}; use one of "
            f"{', '.join(repr(m) for m in CXX_EXCEPTION_MODES)}."
        )
    env._apply_setting("cxx.exceptions", mode)


# =============================================================================
# Toolchain Context - provides variables for build statements
# =============================================================================


@runtime_checkable
class ToolchainContext(Protocol):
    """Toolchain-specific build context.

    Provides values that fill placeholders in command templates, keeping
    domain-specific fields (effective includes/defines, ...) out of the
    core BuildInfo. CompileLinkContext is the C/C++ implementation.
    """

    def get_env_overrides(self) -> dict[str, object]:
        """Return values to set on env.<tool>.* before command expansion.

        Set on the tool namespace so template expressions like
        ${prefix(cc.iprefix, cc.includes)} expand with the effective
        requirements.
        """
        ...


# =============================================================================
# Source Handler - describes how a toolchain handles a source file type
# =============================================================================


CXX_MODULE_INTERFACE_SUFFIXES: frozenset[str] = frozenset(
    {".cppm", ".ixx", ".cxxm", ".c++m"}
)
"""File suffixes recognized as C++20 module interface units.

Includes Microsoft's `.ixx`, Clang's `.cppm`/`.cxxm`/`.c++m`. Both LLVM and
MSVC toolchains accept any of these — the compiler is forced into C++ module
mode via toolchain-specific flags (`/TP /interface` for MSVC, `-x c++-module`
for clang) regardless of which extension the user picks.
"""


PROBED_SOURCE_SUFFIXES: tuple[str, ...] = (
    ".c",
    ".C",
    ".cc",
    ".cpp",
    ".cxx",
    ".c++",
    ".m",
    ".mm",
    ".s",
    ".S",
    ".asm",
    ".rc",
    *sorted(CXX_MODULE_INTERFACE_SUFFIXES),
    ".f",
    ".f90",
    ".for",
    ".swift",
    ".pyx",
    ".cu",
    ".metal",
)
"""Suffixes tried by `BaseToolchain.source_suffixes()`, for error messages only.

Every candidate is checked against the toolchain's own `get_source_handler()`,
so the answer is never *wrong* — at worst it omits an exotic extension whose
builder doesn't declare it in `src_suffixes` either. A toolchain that wants an
exact answer can override `source_suffixes()`.
"""


@dataclass
class SourceHandler:
    """Describes how a toolchain handles a source file type.

    Attributes:
        tool_name: Name of the tool to use (e.g., "cc", "cxx", "latex").
        language: Language of the source (e.g., "c", "cxx", "latex").
        object_suffix: Suffix for compiled objects (e.g., ".o", ".obj", ".aux").
        depfile: Dependency file specification:
            - TargetPath(suffix=".d"): Depfile path derived from target output
            - None: No dependency tracking
        deps_style: Dependency file style (e.g., "gcc", "msvc") or None.
        command_var: Name of the command variable (e.g., "objcmd", "rccmd").
        group_sources: If True, all of a target's sources matching this
                       handler compile in ONE invocation producing one
                       object (whole-module compilation, e.g. Swift). The
                       command template sees all sources; the toolchain
                       can augment the grouped node via setup_group_node().
    """

    tool_name: str
    language: str
    object_suffix: str
    depfile: TargetPath | None = None
    deps_style: str | None = None
    command_var: str = "objcmd"
    group_sources: bool = False


@dataclass(frozen=True)
class PrecompiledHeader:
    """How a toolchain precompiles a header for one language, and uses it.

    The header is a wrapper pcons writes into the build directory, which
    includes the headers a target listed.

    Attributes:
        path: The precompiled header the toolchain writes, beside the
            wrapper.
        build_flags: Added to the compile that makes it.
        use_flags: Added to each compile that uses it. They stay out of
            compile_commands.json, whose readers can't load another
            compiler's precompiled header.
        include_flag: Includes one header ahead of a source (``-include``,
            ``/FI``), joined to its path. compile_commands.json gets one per
            header, so it sees what is compiled.
        from_source: The precompiled header is written by compiling a source
            that includes the wrapper, whose object must be linked (MSVC's
            ``/Yc``), rather than by compiling the wrapper itself.
    """

    path: Path
    build_flags: tuple[str | PathToken, ...]
    use_flags: tuple[str | PathToken, ...]
    include_flag: str
    from_source: bool = False


@dataclass
class AuxiliaryInputHandler:
    """Describes how a toolchain handles auxiliary input files.

    These files are not compiled but passed directly to a downstream tool
    with specific flags. Examples include .def files passed to the linker,
    .bib files passed to bibtex, or asset manifests passed to packers.

    Attributes:
        suffix: File suffix this handles (e.g., ".def")
        flag_template: Flag template for the downstream tool. Use $file for
                      the file path. Example: "/DEF:$file"
        tool: Which downstream tool receives this file (e.g., "link", "bibtex")
        extra_flags: Additional flags to add (once, not per-file). Useful for
                    flags like "/manifest:embed" that should accompany the handler.
    """

    suffix: str
    flag_template: str
    tool: str = "link"
    extra_flags: list[str] | None = None


@dataclass(frozen=True)
class LinkNeeds:
    """What a toolchain's objects need from whichever driver links them.

    Neutral facts, not flags: the linking toolchain writes each its own way
    (``-lgfortran`` or ``libifcoremd.lib``, ``-Wl,-rpath,`` or nothing,
    ``/SUBSYSTEM:CONSOLE`` or ``-Wl,/SUBSYSTEM:CONSOLE``), so no toolchain
    ever writes another one's link flags.

    Attributes:
        libs: Runtime libraries, by name (``gfortran``, ``stdc++``).
        libdirs: Where they are, when the driver wouldn't look there.
        frameworks: macOS frameworks.
        framework_dirs: Where those are.
        rpaths: Where the runtime is found when the program runs.
        relative_rpaths: Where shared libraries this build makes are found
            when the program runs, relative to the linked file's own
            directory (``.`` for beside it), so a build tree that moves
            still runs.
        objects: Files linked as they are (Swift's ``swiftrt.o``).
        sanitizers: Sanitizer runtimes the objects need and don't name
            (``address``). A program has only one of each, so the linking
            toolchain chooses it: link.exe's own, or clang's for clang-cl's
            lld-link.
        console: The entry point is a console ``main`` the objects don't
            define (ifx's is in its runtime), so the linker can't infer
            the subsystem.
        excluded_default_libs: Libraries the objects name as defaults
            (MSVC's ``/DEFAULTLIB``) that the link must leave out: clang-cl's
            OpenMP objects name MSVC's vcomp, which libomp replaces, and
            cudart_static.lib the static C runtime, which a ``/MD`` program
            doesn't link.
    """

    libs: tuple[str, ...] = ()
    libdirs: tuple[str, ...] = ()
    frameworks: tuple[str, ...] = ()
    framework_dirs: tuple[str, ...] = ()
    rpaths: tuple[str, ...] = ()
    relative_rpaths: tuple[str, ...] = ()
    objects: tuple[str, ...] = ()
    sanitizers: tuple[str, ...] = ()
    console: bool = False
    excluded_default_libs: tuple[str, ...] = ()

    def __or__(self, other: LinkNeeds) -> LinkNeeds:
        """Both sets of needs, each value once, in first-seen order."""

        def both(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(dict.fromkeys((*a, *b)))

        return LinkNeeds(
            libs=both(self.libs, other.libs),
            libdirs=both(self.libdirs, other.libdirs),
            frameworks=both(self.frameworks, other.frameworks),
            framework_dirs=both(self.framework_dirs, other.framework_dirs),
            rpaths=both(self.rpaths, other.rpaths),
            relative_rpaths=both(self.relative_rpaths, other.relative_rpaths),
            objects=both(self.objects, other.objects),
            sanitizers=both(self.sanitizers, other.sanitizers),
            console=self.console or other.console,
            excluded_default_libs=both(
                self.excluded_default_libs, other.excluded_default_libs
            ),
        )


# =============================================================================
# Toolchain Registry
# =============================================================================


def abi_compatible(abi: str | None, required: str | None) -> bool:
    """Whether a toolchain with *abi* can join one requiring *required*:
    equal tags, or either one undeclared (see BaseToolchain.abi)."""
    return abi is None or required is None or abi == required


@dataclass
class _FinderEntry:
    """A registered auto-detection finder (see ToolchainRegistry.register_finder)."""

    finder: Callable[..., BaseToolchain | None]
    description: str = ""
    # Whether the finder takes ``abi=`` to choose among compatible toolchains.
    takes_abi: bool = False


@dataclass(frozen=True)
class _LazyEntry:
    """A toolchain module not yet imported (see ToolchainRegistry.register_lazy)."""

    module: str
    category: str = "general"
    description: str = ""


class ToolchainRegistry:
    """Registry for toolchains that support auto-discovery.

    Toolchains register themselves with metadata needed for automatic
    detection and instantiation. This lets the finders (find_c_toolchain()
    and the rest) work without hardcoding toolchain-specific information.

    Example:
        # In gcc.py, after class definition:
        toolchain_registry.register(
            GccToolchain,
            aliases=["gcc", "gnu"],
            check_command="gcc",
            tool_classes=[GccCCompiler, GccCxxCompiler, GccArchiver, GccLinker],
            category="c",
        )
    """

    def __init__(self) -> None:
        self._toolchains: dict[str, ToolchainEntry] = {}
        self._finders: dict[str, _FinderEntry] = {}
        self._lazy: dict[str, _LazyEntry] = {}
        # Every register_lazy() declaration ever made, kept after
        # materialization so the declarations stay checkable against what
        # the modules actually register (see tests/toolchains).
        self._lazy_declared: dict[str, _LazyEntry] = {}

    def register_lazy(
        self,
        names: Sequence[str],
        module: str,
        *,
        category: str = "general",
        description: str = "",
    ) -> None:
        """Declare that importing *module* registers the given names.

        The module is imported the first time one of the names is looked up,
        or the first time its category is searched, and its own
        ``register()``/``register_finder()`` calls take over from there.
        This keeps `import pcons` from paying for every toolchain up front
        while name-based lookup still finds them all.
        """
        entry = _LazyEntry(module=module, category=category, description=description)
        for name in names:
            self._lazy[name.lower()] = entry
            self._lazy_declared[name.lower()] = entry

    def lazy_declarations(self) -> dict[str, _LazyEntry]:
        """All register_lazy() declarations, materialized or not."""
        return dict(self._lazy_declared)

    def _materialize(self, key: str) -> None:
        """Import the module lazily declared for *key*, if any."""
        entry = self._lazy.pop(key, None)
        if entry is None:
            return
        import importlib

        importlib.import_module(entry.module)

    def _materialize_category(self, category: str) -> None:
        """Import every lazily-declared module in *category*."""
        for key, entry in list(self._lazy.items()):
            if entry.category == category:
                self._materialize(key)

    def register_finder(
        self,
        names: Sequence[str],
        finder: Callable[..., BaseToolchain | None],
        *,
        description: str = "",
        takes_abi: bool = False,
    ) -> None:
        """Register an auto-detection finder under one or more names.

        Finders are curated entry points like ``find_c_toolchain`` that pick
        the best available toolchain for a language or platform. ``resolve()``
        checks finder names before toolchain aliases, so a finder can shadow
        an alias of the same name with richer detection and error reporting.

        Args:
            names: Names the finder responds to (e.g., ["c", "c++", "cpp"]).
            finder: Callable returning a configured toolchain, or None if
                nothing suitable is available (resolve() turns that into an
                error). May also raise with a descriptive message.
            description: Short human-readable description for listings.
            takes_abi: The finder takes ``abi=``, to choose among the
                toolchains compatible with an environment's (see
                BaseToolchain.abi).
        """
        entry = _FinderEntry(
            finder=finder, description=description, takes_abi=takes_abi
        )
        for name in names:
            self._finders[name.lower()] = entry

    def known_names(self) -> dict[str, str]:
        """All resolvable names (finders and aliases) with descriptions.

        Used for the generated ``KnownToolchain`` Literal and for error
        messages. Finder names come first so their descriptions win when a
        name is both a finder and an alias.
        """
        names: dict[str, str] = {}
        for alias, lazy_entry in self._lazy.items():
            names[alias] = lazy_entry.description
        for alias, tc_entry in self._toolchains.items():
            names[alias] = tc_entry.description
        for name, f_entry in self._finders.items():
            names[name] = f_entry.description
        return dict(sorted(names.items()))

    def resolve(
        self, spec: str | Sequence[str], *, abi: str | None = None
    ) -> BaseToolchain:
        """Resolve a toolchain name (or preference list) to a toolchain.

        A single string is either a finder name ("c", "fortran", ...) for
        auto-detection, or a specific toolchain alias ("gcc", "msvc", ...)
        which must be available. A sequence is a preference list: the first
        name that resolves to an available toolchain wins, passing over any
        that the user's ``$CC``, ``$CXX`` or ``$FC`` contradicts.

        Args:
            spec: Toolchain name, or a preference-ordered list of names.
            abi: The ABI the toolchain must be compatible with (see
                BaseToolchain.abi). A finder picks among the compatible
                toolchains; a name that resolves to an incompatible one
                is an error.

        Returns:
            A configured toolchain ready for use.

        Raises:
            ValueError: If a name is unknown (lists all known names).
            RuntimeError: If the named toolchain(s) are not available, or
                not compatible with *abi*.
        """
        if isinstance(spec, str):
            return self._resolve_one(spec, abi)

        errors: list[str] = []
        for name in spec:
            try:
                return self._resolve_one(name, abi)
            except (RuntimeError, ValueError) as e:
                errors.append(f"{name}: {e}")
        raise PconsRuntimeError(
            "No toolchain available from preference list "
            f"{list(spec)}:\n  " + "\n  ".join(errors)
        )

    def _resolve_one(self, name: str, abi: str | None = None) -> BaseToolchain:
        toolchain = self._find_one(name, abi)
        if not abi_compatible(toolchain.abi, abi):
            subject = name if name == toolchain.name else f"{name} ({toolchain.name})"
            raise PconsRuntimeError(self.abi_mismatch(subject, toolchain, abi))
        return toolchain

    def _find_one(self, name: str, abi: str | None) -> BaseToolchain:
        key = name.lower()
        if key not in self._finders and key not in self._toolchains:
            self._materialize(key)

        finder = self._finders.get(key)
        if finder is not None:
            toolchain = (
                finder.finder(abi=abi)
                if finder.takes_abi and abi is not None
                else finder.finder()
            )
            if toolchain is None:
                raise PconsRuntimeError(f"No '{name}' toolchain found on this system")
            return toolchain

        entry = self._toolchains.get(key)
        if entry is not None:
            problem = entry.unavailable_reason(name)
            if problem is not None:
                raise PconsRuntimeError(problem)
            return entry.create_toolchain()

        known = ", ".join(sorted({*self._finders, *self._toolchains, *self._lazy}))
        raise PconsValueError(f"Unknown toolchain '{name}'. Known names: {known}")

    def register(
        self,
        toolchain_class: type[BaseToolchain],
        *,
        aliases: list[str],
        check_command: str,
        tool_classes: list[type[BaseTool]],
        category: str = "general",
        platforms: list[str] | None = None,
        description: str = "",
        finder: str = "",
        is_available: Callable[[], bool] | None = None,
    ) -> None:
        """Register a toolchain for auto-discovery.

        Args:
            toolchain_class: The toolchain class to register.
            aliases: Names this toolchain responds to (e.g., ["llvm", "clang"]).
            check_command: Command to check for availability (e.g., "clang").
            tool_classes: Tool classes to instantiate when using this toolchain.
            category: Category for grouping (e.g., "c", "python", "rust").
            platforms: Platform names where this toolchain is available
                       (e.g., ["linux", "darwin", "win32"]). Uses sys.platform values.
            description: Short human-readable description of the toolchain.
            finder: Name of the finder function (e.g., "find_c_toolchain()").
            is_available: Optional custom availability check. If provided, called
                instead of ``shutil.which(check_command)``. Should return True
                if the toolchain can be used.
        """
        entry = ToolchainEntry(
            toolchain_class=toolchain_class,
            aliases=aliases,
            check_command=check_command,
            tool_classes=tool_classes,
            category=category,
            platforms=platforms or [],
            description=description,
            finder=finder,
            is_available=is_available,
        )
        # Register under all aliases
        for alias in aliases:
            self._toolchains[alias.lower()] = entry

    def get(self, name: str) -> ToolchainEntry | None:
        """Get toolchain entry by name."""
        key = name.lower()
        if key not in self._toolchains:
            self._materialize(key)
        return self._toolchains.get(key)

    def find_available(
        self,
        category: str,
        prefer: list[str] | None = None,
        abi: str | None = None,
    ) -> BaseToolchain | None:
        """Find the first available toolchain in a category.

        Args:
            category: Category to search (e.g., "c").
            prefer: Ordered list of toolchain names to try first.
            abi: Only toolchains compatible with this ABI qualify (see
                BaseToolchain.abi).

        Returns:
            A configured toolchain, or None if none available.
        """
        self._materialize_category(category)

        # Collect unique entries in preference order
        entries_to_try: list[ToolchainEntry] = []
        seen_classes: set[type] = set()

        # First, try preferred toolchains in order
        if prefer:
            for name in prefer:
                entry = self.get(name)
                if entry and entry.category == category:
                    if entry.toolchain_class not in seen_classes:
                        entries_to_try.append(entry)
                        seen_classes.add(entry.toolchain_class)

        # Then try any remaining toolchains in the category
        for entry in self._toolchains.values():
            if entry.category == category:
                if entry.toolchain_class not in seen_classes:
                    entries_to_try.append(entry)
                    seen_classes.add(entry.toolchain_class)

        # Try each entry
        for entry in entries_to_try:
            if entry.unavailable_reason(entry.aliases[0]) is None:
                toolchain = entry.create_toolchain()
                if abi_compatible(toolchain.abi, abi):
                    return toolchain

        return None

    def no_compatible_toolchain(
        self, category: str, label: str, abi: str, tried: list[str]
    ) -> RuntimeError:
        """The error for finding no *category* toolchain compatible with
        *abi*, naming the ones that would be."""
        compatible = self.names_with_abi(category, abi)
        return RuntimeError(
            f"No {label} toolchain compatible with the '{abi}' ABI found. "
            f"Tried: {', '.join(tried)}. Install one that is"
            + (f" ({', '.join(compatible)})" if compatible else "")
            + ", and put it on PATH."
        )

    def abi_mismatch(self, subject: str, toolchain: Toolchain, abi: str | None) -> str:
        """Why *toolchain*, which *subject* chose, can't join one requiring
        *abi*, and which toolchains could."""
        category = self._category_of(toolchain)
        compatible = self.names_with_abi(category, abi) if category else []
        return (
            f"{subject} follows the '{toolchain.abi}' ABI, not the '{abi}' one "
            f"required here, so their objects can't be linked together."
            + (
                f" Compatible {category} toolchains: {', '.join(compatible)}."
                if compatible
                else ""
            )
        )

    def names_with_abi(self, category: str, abi: str | None) -> list[str]:
        """The registered *category* toolchains compatible with *abi*, by
        their first alias: what to suggest when one doesn't match."""
        self._materialize_category(category)
        names: list[str] = []
        seen: set[type] = set()
        for entry in self._toolchains.values():
            if entry.category != category or entry.toolchain_class in seen:
                continue
            seen.add(entry.toolchain_class)
            if abi_compatible(entry.create_toolchain().abi, abi):
                names.append(entry.aliases[0])
        return names

    def _category_of(self, toolchain: Toolchain) -> str | None:
        """The registered category of *toolchain*'s class, if any."""
        for entry in self._toolchains.values():
            if entry.toolchain_class is type(toolchain):
                return entry.category
        return None

    def get_tried_names(
        self,
        category: str,
        prefer: list[str] | None = None,
    ) -> list[str]:
        """Get the list of toolchain names that would be tried."""
        self._materialize_category(category)

        tried: list[str] = []
        seen_classes: set[type] = set()

        if prefer:
            for name in prefer:
                entry = self.get(name)
                if entry and entry.category == category:
                    if entry.toolchain_class not in seen_classes:
                        tried.append(entry.aliases[0] if entry.aliases else name)
                        seen_classes.add(entry.toolchain_class)

        for entry in self._toolchains.values():
            if entry.category == category:
                if entry.toolchain_class not in seen_classes:
                    tried.append(entry.aliases[0] if entry.aliases else "unknown")
                    seen_classes.add(entry.toolchain_class)

        return tried


class ToolchainEntry:
    """Metadata for a registered toolchain."""

    def __init__(
        self,
        toolchain_class: type[BaseToolchain],
        aliases: list[str],
        check_command: str,
        tool_classes: list[type[BaseTool]],
        category: str,
        platforms: list[str] | None = None,
        description: str = "",
        finder: str = "",
        is_available: Callable[[], bool] | None = None,
    ) -> None:
        self.toolchain_class = toolchain_class
        self.aliases = aliases
        self.check_command = check_command
        self.tool_classes = tool_classes
        self.category = category
        self.platforms = platforms or []
        self.description = description
        self.finder = finder
        self.is_available = is_available

    def unavailable_reason(self, name: str) -> str | None:
        """Why this toolchain, asked for as *name*, can't be used here, or
        None if it can.

        A compiler the user chose with its variable (``$CC``, ``$FC``,
        ``$CUDACXX``, ...) proves the toolchain is there, as long as it
        belongs to the toolchain's family; auto-detection follows the same
        rule. Otherwise the toolchain's own check decides, or its command
        on PATH.
        """
        from pcons.tools.tool import resolve_env_cmd_override

        tools = [tool_class() for tool_class in self.tool_classes]
        if any(
            resolve_env_cmd_override(tool.env_var)
            for tool in tools
            if tool.env_var and tool.language
        ):
            return self.create_toolchain().compiler_override_conflict()
        if self.is_available is not None:
            available = self.is_available()
        else:
            available = shutil.which(self.check_command) is not None
        if available:
            return None
        return (
            f"Toolchain '{name}' is not available "
            f"(no usable '{self.check_command}' on PATH)"
        )

    def create_toolchain(self) -> BaseToolchain:
        """A toolchain instance with its tools."""
        toolchain = self.toolchain_class()
        toolchain._tools = {}
        for tool_class in self.tool_classes:
            tool = tool_class()
            toolchain._tools[tool.name] = tool
        return toolchain


# Global registry instance
toolchain_registry = ToolchainRegistry()


@runtime_checkable
class Toolchain(Protocol):
    """Protocol for toolchains.

    A Toolchain represents a coordinated set of tools that work together.
    Switching toolchains switches all related tools atomically.
    """

    @property
    def name(self) -> str:
        """Toolchain name (e.g., 'gcc', 'llvm', 'msvc')."""
        ...

    @property
    def tools(self) -> dict[str, Tool]:
        """Tools in this toolchain, keyed by tool name."""
        ...

    def tool_command(self, name: str) -> str | None:
        """The program tool *name* runs (see BaseToolchain.tool_command)."""
        ...

    def implicit_include_dirs(self, compiler: str, tool: str) -> frozenset[str]:
        """Where *compiler* finds headers unasked (see BaseToolchain)."""
        ...

    def system_include_flags(self) -> list[str]:
        """Flags a compile with system includes also needs (see BaseToolchain)."""
        ...

    @property
    def abi(self) -> str | None:
        """Which binary interface this toolchain's objects follow, as an
        opaque tag (see BaseToolchain.abi)."""
        ...

    def setup(self, env: Environment) -> None:
        """Add all tools to an environment.

        Args:
            env: Environment to set up.
        """
        ...

    def setup_presets(self, env: Environment) -> list[Preset]:
        """Presets to apply right after setup (attributed by explain())."""
        ...

    def make_variant_preset(self, variant: str, **kwargs: Any) -> Preset:
        """Build the Preset for build variant *variant* ("debug",
        "release"); each toolchain defines its own semantics."""
        ...

    def make_feature_preset(
        self, name: str, target: Platform | None = None
    ) -> Preset | None:
        """Build a built-in feature Preset by name, for the *target*
        platform (None: the build machine), or None if not known."""
        ...

    def make_cxx_standard_preset(self, standard: int) -> Preset | None:
        """Build a Preset selecting the C++ *standard* (e.g. 20), or None
        if not C++."""
        ...

    def make_setting_preset(self, name: str, *args: Any) -> Preset | None:
        """Realize tool setting *name* (``"cxx.standard"``), or None."""
        ...

    def make_arch_preset(self, arch: str) -> Preset | None:
        """The target-arch Preset for *arch* (``-arch`` on macOS,
        ``/MACHINE:`` on MSVC), or None if it has none."""
        ...

    def make_runtime_preset(
        self, linkage: str, variant: str, target: Platform
    ) -> Preset | None:
        """The Preset linking this toolchain's runtimes as *linkage*
        ("shared" or "static") under *variant*, building for *target*, or
        None if it has none."""
        ...

    def make_target_preset(self, cross: Any) -> Preset:
        """The Preset realizing cross target *cross* (a CrossPreset)."""
        ...

    def link_driver(self, language: str, env: Environment) -> str | None:
        """The command that links a program whose strongest language is
        *language*, compiled by this toolchain in *env*, or None."""
        ...

    def tool_setting(self, tool: str, name: str) -> Callable[..., None] | None:
        """Return a setting method for ``env.<tool>.<name>``, or None."""
        ...

    def compile_link_context_class(self) -> type[CompileLinkContext]:
        """Return the CompileLinkContext subclass for compile/link commands."""
        ...

    def get_source_handler(self, suffix: str) -> SourceHandler | None:
        """Return handler for source file suffix, or None if not handled."""
        ...

    def source_suffixes(self) -> list[str]:
        """Suffixes this toolchain compiles (for diagnostics)."""
        ...

    def setup_group_node(self, node: Any, target: Target, env: Environment) -> None:
        """Augment a grouped (whole-module) compile node; usually a no-op."""
        ...

    def precompiled_header(
        self, language: str, wrapper: Path
    ) -> PrecompiledHeader | None:
        """How this toolchain precompiles *wrapper* for *language*, or None
        (see BaseToolchain)."""
        ...

    def get_auxiliary_input_handler(self, suffix: str) -> AuxiliaryInputHandler | None:
        """Return handler for auxiliary input files, or None if not handled."""
        ...

    def get_object_suffix(self) -> str:
        """Return the object file suffix for this toolchain."""
        ...

    def get_static_library_name(self, name: str) -> str:
        """Return filename for a static library."""
        ...

    def get_shared_library_name(self, name: str) -> str:
        """Return filename for a shared library."""
        ...

    def get_program_name(self, name: str) -> str:
        """Return filename for a program."""
        ...

    def get_output_prefix(
        self, target_type: str, target: Platform | None = None
    ) -> str:
        """Return the default output filename prefix for a target type.

        E.g., "lib" for shared/static libraries on Unix, "" on Windows.

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for. None means the build machine.
        """
        ...

    def get_output_suffix(
        self, target_type: str, target: Platform | None = None
    ) -> str:
        """Return the default output filename suffix for a target type.

        E.g., ".so" / ".dylib" / ".dll" for shared libraries.

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for. None means the build machine.
        """
        ...

    def get_import_library_name(
        self, shared_library_name: str, target: Platform | None = None
    ) -> str | None:
        """Return the import library this link writes, or None if it writes none.

        Args:
            shared_library_name: The shared library's filename.
            target: Platform being built for. None means the build machine.
        """
        ...

    def get_install_dir(self, target_type: str, target: Platform | None = None) -> str:
        """Return the conventional install subdirectory for a target type.

        E.g., "bin" for programs, "lib" for static libraries, and "bin" or
        "lib" for shared libraries depending on the target platform.

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for. None means the build machine.
        """
        ...

    def get_compile_flags_for_target_type(
        self,
        target_type: str,
        env: Environment | None = None,
        *,
        pic: bool | None = None,
    ) -> list[str]:
        """Return additional compile flags needed for the target type, for
        the platform *env* builds for. *pic* is the target's ``pic``
        option: False keeps a static or object library from compiling as
        position-independent code."""
        ...

    def whole_archive_tokens(
        self, archive: PathToken, env: Environment | None = None
    ) -> list[FlagToken] | None:
        """How this linker takes an archive whose every object is linked in
        (the ``whole_archive`` option), in the archive's place on the link
        line; None if it can't."""
        ...

    def link_group_tokens(
        self, archives: Sequence[FlagToken], env: Environment | None = None
    ) -> list[FlagToken] | None:
        """How this linker takes archives that need each other's symbols.

        Static libraries may link each other in a cycle. A linker that
        rescans its archives (Apple's ld, MSVC's link) needs nothing and
        answers None: the archives stay ordinary link inputs. GNU ld and
        lld need them grouped, and answer the tokens to put on the link
        line in their place.
        """
        ...

    def get_link_flags_for_target(
        self,
        target: Target,
        output_name: str,
        existing_flags: Sequence[FlagToken],
    ) -> list[FlagToken]:
        """Return additional target-specific link flags (e.g. install_name,
        SONAME). *existing_flags* lets the toolchain skip defaults the user
        already overrode.
        """
        ...

    def get_separated_arg_flags(self) -> frozenset[str]:
        """Return flags (like -framework, -arch) whose argument is a separate
        token, for flag deduplication."""
        ...

    def get_path_flags(self, tool: str) -> frozenset[str]:
        """Return flags (like -I, -isystem) whose argument is a path, on
        *tool*'s command line.

        Generators use this to rewrite the paths in flags relative to where
        the build tool runs, in both the joined (``-Ifoo``) and separate
        (``-I foo``) forms, with the flags of the tool a command runs.
        """
        ...

    def get_archiver_tool_name(self) -> str:
        """Return the archiver tool name ("ar" for GCC, "lib" for MSVC)."""
        ...

    def link_needs(
        self,
        target: Target,
        languages: set[str],
        link_language: str,
        env: Environment,
    ) -> LinkNeeds:
        """What this toolchain's objects of *languages* need from a link
        led by *link_language*."""
        ...

    def realize_link_needs(
        self,
        needs: LinkNeeds,
        target: Target,
        existing_flags: Sequence[FlagToken],
        driver: str | None = None,
    ) -> list[FlagToken]:
        """Link flags for the needs that aren't libraries, as this
        toolchain's linker takes them. *driver* is the command that links."""
        ...

    def after_resolve(
        self,
        project: Any,
        source_obj_by_language: dict[str, list[Any]],
    ) -> None:
        """Optional post-resolution hook, called before command expansion.

        Args:
            project: The resolved project.
            source_obj_by_language: All (source_path, obj_node) pairs grouped
                by language (e.g., ``{"fortran": [...], "cxx": [...]}``.
        """
        ...


# Methods a toolchain once overrode to realize a setting, and what the
# environment asks instead (see BaseToolchain.__init_subclass__).
_REPLACED_METHODS = {
    "apply_variant": "make_variant_preset",
    "apply_target_arch": "make_arch_preset",
    "apply_cross_preset": "make_target_preset",
    "apply_preset": "make_feature_preset",
}


class BaseToolchain:
    """Base class for toolchains.

    Provides common functionality for toolchains. Its tools are set by
    whatever makes it: the registry (ToolchainEntry.create_toolchain) or a
    finder.
    """

    # Tool namespaces this toolchain installs into env._tools at setup.
    # Concrete subclasses override this; the generator reads it to build
    # the Environment typing stub.
    TOOL_NAMES: ClassVar[tuple[str, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Refuse an override of a method the environment no longer calls,
        which would otherwise be skipped without a word."""
        super().__init_subclass__(**kwargs)
        for old, new in _REPLACED_METHODS.items():
            if old in cls.__dict__:
                raise PconsTypeError(
                    f"{cls.__name__} overrides {old}(), which pcons no longer "
                    f"calls: the environment applies what {new}() returns. "
                    f"Override {new}() instead."
                )

    def __init__(self, name: str = "") -> None:
        """Initialize a toolchain.

        Args:
            name: Toolchain name. Subclasses should always provide this.
        """
        self._name = name
        self._tools: dict[str, Tool] = {}

    @property
    def name(self) -> str:
        return self._name

    @property
    def tools(self) -> dict[str, Tool]:
        return self._tools

    @property
    def abi(self) -> str | None:
        """Which binary interface this toolchain's objects follow.

        An opaque tag: toolchains whose objects link together share one
        (on Windows, "msvc" for MSVC, clang-cl, flang and ifx; "mingw" for
        gcc and gfortran). Only equality matters, and None — the default —
        means "links with anything", so a toolchain that never meets an
        incompatible one needs no tag. A toolchain added to an environment
        must match the environment's primary one (Environment.add_toolchain).
        """
        return None

    def setup(self, env: Environment) -> None:
        """Set up all tools in the environment."""
        for tool in self._tools.values():
            tool.setup(env)

    # =========================================================================
    # Presets (variants, features, cross targets)
    #
    # Variants, feature presets, and cross-compilation targets all reduce to a
    # declarative Preset (a bundle of ToolContributions). Toolchains build them
    # via the make_*_preset() / *_contributions() hooks below; Environment.apply()
    # applies the opaque tokens and records the preset so it can be explained.
    # =========================================================================

    # Compiler family this toolchain's compilers belong to ("gcc", "llvm",
    # "msvc", "clang-cl", "gfortran", ...), used to validate $CC/$CXX/$FC
    # overrides. None skips validation.
    ENV_COMPILER_FAMILY: str | None = None

    def setup_presets(self, env: Environment) -> list[Preset]:
        """Presets this toolchain applies right after setup.

        Runs after the environment records the toolchain's baseline, so
        anything returned here is attributed by explain() to the preset
        (e.g. ``cc.cmd <- wasi-sdk``) instead of blending into the
        toolchain defaults. This is how a toolchain points tools at a
        detected SDK declaratively rather than mutating env attributes in
        setup() (docs/presets.md).

        The base implementation realizes the conventional selection env
        vars (``$CC``, ``$CXX``, ...) each tool declares via
        ``Tool.env_var`` — one preset per variable, so ``explain()``
        shows e.g. ``cxx.cmd <- $CXX``. SDK-owned toolchains (emscripten,
        wasi) override this without calling super(), deliberately ignoring
        the env vars — the CMake/Visual-Studio-generator precedent.
        """
        from pcons.tools.tool import resolve_env_cmd_override

        conflict = self.compiler_override_conflict()
        if conflict is not None:
            raise PconsValueError(conflict)
        by_var: dict[str, list[str]] = {}  # env var -> tool names (AR is shared)
        for tool in self._tools.values():
            if tool.env_var:
                by_var.setdefault(tool.env_var, []).append(tool.name)
        presets: list[Preset] = []
        for var, tool_names in by_var.items():
            path = resolve_env_cmd_override(var)
            if path is None:
                continue
            presets.append(
                Preset(
                    name=f"${var}",
                    category="env",
                    contributions=tuple(
                        ToolContribution(name, cmd=path) for name in tool_names
                    ),
                )
            )
        return presets

    def tool_command(self, name: str) -> str | None:
        """The program this toolchain's tool *name* runs: what its variable
        (``$CXX``) chooses, else its default command, found on PATH. Every
        question about the compiler that will build asks this. None if this
        toolchain has no such tool."""
        import shutil

        from pcons.tools.tool import resolve_env_cmd_override

        tool = self._tools.get(name)
        if tool is None:
            return None
        chosen = resolve_env_cmd_override(tool.env_var) if tool.env_var else None
        if chosen is not None:
            return chosen
        cmd = tool.default_vars().get("cmd")
        return (shutil.which(cmd) or cmd) if isinstance(cmd, str) else None

    def implicit_include_dirs(self, compiler: str, tool: str) -> frozenset[str]:
        """The directories *compiler*, run as this toolchain's *tool*,
        searches for headers without being told, resolved. A package's
        system include directory among them is left to the compiler: named
        as a system include it would move ahead in the search. Base: none
        known."""
        return frozenset()

    def system_include_flags(self) -> list[str]:
        """Flags a compile needs whenever it has system include directories,
        beyond the directories themselves. Base: none."""
        return []

    def compiler_override_conflict(self) -> str | None:
        """The error to give when the user's ``$CC``, ``$CXX`` or ``$FC``
        chooses a compiler from another family than this toolchain's, else
        None.

        The user asked for two contradictory things (e.g. ``CXX=g++-15``
        with ``toolchain="msvc"``); applying one silently would misbuild.
        An unclassifiable binary (a compiler wrapper) is accepted.
        """
        expected = self.ENV_COMPILER_FAMILY
        if expected is None:
            return None
        from pcons.configure.compiler_id import compiler_family
        from pcons.tools.tool import resolve_env_cmd_override

        declared = {tool.env_var for tool in self._tools.values()}
        for var in ("CC", "CXX", "FC"):
            path = resolve_env_cmd_override(var) if var in declared else None
            if path is None:
                continue
            family = compiler_family(path)
            if family is not None and family != expected:
                return (
                    f"${var} is set to '{path}', which is a {family}-family "
                    f"compiler, but the requested toolchain is '{self.name}' "
                    f"({expected} family). Unset ${var} or use the matching "
                    f'toolchain (e.g. toolchain="{family}", or auto-detection, '
                    f"which follows ${var})."
                )
        return None

    def make_variant_preset(self, variant: str, **kwargs: Any) -> Preset:
        """Build a variant Preset. Base contributes no flags."""
        return Preset(
            name=variant,
            category="variant",
            exclusive_group=VARIANT_GROUP,
            contributions=tuple(self._variant_contributions(variant, **kwargs)),
        )

    def _variant_contributions(
        self, variant: str, **kwargs: Any
    ) -> list[ToolContribution]:
        """Tool contributions for a variant. Base knows no variants."""
        return []

    def make_arch_preset(self, arch: str) -> Preset | None:
        """The target-arch Preset for *arch*, or None if this toolchain
        realizes none.

        The environment asks every toolchain before it applies any.
        Override this to realize an arch, refuse one (raise), or declare a
        no-op (a preset with no contributions, as WasmToolchain does for
        wasm32). None for a toolchain whose compilers take part is an
        error, so a custom toolchain that doesn't handle an arch is
        fail-fast by default (docs/presets.md, "Preset application").
        """
        contribs = tuple(self._arch_contributions(arch))
        if not contribs:
            return None
        return Preset(name=arch, category="arch", arch=arch, contributions=contribs)

    def _arch_contributions(self, arch: str) -> list[ToolContribution]:
        """Tool contributions for a target arch. Base realizes none."""
        return []

    def make_runtime_preset(
        self, linkage: str, variant: str, target: Platform
    ) -> Preset | None:
        """The Preset linking this toolchain's language runtimes as
        *linkage* ("shared" or "static"), or None if it realizes none.

        The environment realizes it again whenever the variant or the
        platform built for changes, since either can change it: an
        MSVC-ABI runtime has a debug build. A toolchain may raise for a
        linkage it can't, or return a preset with no contributions for
        one its runtimes already are (WebAssembly's, always static).
        """
        contribs = self._runtime_contributions(linkage, variant, target)
        if contribs is None:
            return None
        return Preset(
            name=linkage,
            category="runtime",
            exclusive_group=RUNTIME_LINKAGE_GROUP,
            contributions=tuple(contribs),
        )

    def _runtime_contributions(
        self, linkage: str, variant: str, target: Platform
    ) -> list[ToolContribution] | None:
        """Tool contributions for a runtime linkage, or None. Base
        realizes none."""
        return None

    def make_cxx_standard_preset(self, standard: int) -> Preset | None:
        """Build a C++-standard Preset, or None if this toolchain has no C++.
        One standard replaces another.

        The flag spelling is toolchain-specific (``-std=c++20`` vs
        ``/std:c++20``); subclasses provide it via ``_cxx_standard_flag``.
        """
        flag = self._cxx_standard_flag(standard)
        if flag is None:
            return None
        return Preset(
            name=f"c++{standard}",
            category="language",
            contributions=(ToolContribution("cxx", flags=(flag,)),),
            exclusive_group=CXX_STANDARD_GROUP,
        )

    def _cxx_standard_flag(self, standard: int) -> str | None:
        """Compiler flag selecting C++ *standard*, or None if not a C++ toolchain."""
        return None

    def make_cxx_exceptions_preset(self, mode: str) -> Preset | None:
        """Build the Preset for C++ exception *mode*, or None if this
        toolchain has no C++. One mode replaces another."""
        flags = self._cxx_exception_flags(mode)
        if flags is None:
            return None
        return Preset(
            name=f"exceptions-{mode}",
            category="language",
            contributions=(ToolContribution("cxx", flags=flags),),
            exclusive_group=CXX_EXCEPTIONS_GROUP,
        )

    def _cxx_exception_flags(self, mode: str) -> tuple[str, ...] | None:
        """Compiler flags for C++ exception *mode*, or None if not a C++
        toolchain. Raises for a mode the compiler can't do."""
        return None

    def link_driver(self, language: str, env: Environment) -> str | None:
        """The command that links a program whose strongest language is
        *language*, when this toolchain compiled those objects in *env*:
        ``g++`` for C++, ``gfortran`` for Fortran. None when its objects
        need no driver of their own, as an MSVC-ABI compiler's, whose
        objects name their runtimes. Base: None."""
        return None

    def make_setting_preset(self, name: str, *args: Any) -> Preset | None:
        """Realize the tool setting *name* with *args*, or None if this
        toolchain has no such setting. ``"cxx.standard"`` is
        ``env.cxx.set_standard``; toolchains add their own (Swift's
        ``"swiftc.cxx_interop"``)."""
        if name == "cxx.standard":
            return self.make_cxx_standard_preset(*args)
        if name == "cxx.exceptions":
            return self.make_cxx_exceptions_preset(*args)
        return None

    def tool_setting(self, tool: str, name: str) -> Callable[..., None] | None:
        """Return a setting method ``(env, *args) -> None`` for ``env.<tool>.<name>``.

        Settings are domain methods exposed on a tool namespace (e.g.
        ``env.cxx.set_standard``). The realization stays per-toolchain
        (``make_cxx_standard_preset`` etc.); a toolchain that doesn't realize a
        setting simply no-ops. Returns None for unknown settings. See
        docs/presets.md.
        """
        if tool == "cxx" and name == "set_standard":
            return _cxx_set_standard
        if tool == "cxx" and name == "set_exceptions":
            return _cxx_set_exceptions
        return None

    # Named feature presets for this toolchain, keyed by preset name. Each value
    # maps "compile_flags"/"link_flags" to flag lists, realized on the
    # toolchain's compile tools (see _feature_preset_tools). Subclasses populate
    # this; the built-in flags live here, near the toolchain. See docs/presets.md.
    FEATURE_PRESETS: dict[str, dict[str, list[str]]] = {}

    def _feature_preset_tools(self) -> tuple[str, ...]:
        """Compile tools that feature-preset compile_flags apply to.

        Defaults to the C/C++ compilers; Fortran-style toolchains override
        (e.g. ``("fc",)``).
        """
        return ("cc", "cxx")

    def make_feature_preset(
        self, name: str, target: Platform | None = None
    ) -> Preset | None:
        """Build a feature Preset by name, or None if this toolchain lacks it.

        Realizes the named entry's compile flags on the toolchain's compile
        tools and link flags on ``link``, as :meth:`_feature_spec` gives
        them for *target* (None: the build machine). See docs/presets.md.
        """
        from pcons.configure.platform import get_platform

        spec = self._feature_spec(name, target or get_platform())
        if spec is None:
            return None
        contribs: list[ToolContribution] = []
        compile_flags = spec.get("compile_flags", [])
        if compile_flags:
            for tool in self._feature_preset_tools():
                contribs.append(ToolContribution(tool, flags=tuple(compile_flags)))
        link_flags = spec.get("link_flags", [])
        if link_flags:
            contribs.append(ToolContribution("link", flags=tuple(link_flags)))
        return Preset(name=name, category="feature", contributions=tuple(contribs))

    def _feature_spec(self, name: str, target: Platform) -> dict[str, list[str]] | None:
        """The FEATURE_PRESETS entry *name* for building for *target*."""
        return self.FEATURE_PRESETS.get(name)

    def make_target_preset(self, cross: Any) -> Preset:
        """Convert a CrossPreset descriptor into a Preset."""
        return Preset(
            name=getattr(cross, "name", "target"),
            category="target",
            arch=getattr(cross, "arch", None),
            contributions=tuple(self._target_contributions(cross)),
        )

    def _target_contributions(self, cross: Any) -> list[ToolContribution]:
        """Tool contributions for a cross target (extra flags, cmd overrides).

        Toolchains extend this (UnixToolchain adds triple/sysroot; WasmToolchain
        narrows it to extra flags only). The preset's `arch` is metadata, not a
        flag source: the triple already encodes the CPU, and arch-flag
        vocabulary belongs to the set_target_arch knob (see docs/presets.md).
        """
        contribs: list[ToolContribution] = []
        contribs.extend(self._extra_flag_contributions(cross))
        contribs.extend(self._cmd_contributions(cross))
        return contribs

    @staticmethod
    def _extra_flag_contributions(cross: Any) -> list[ToolContribution]:
        """cc/cxx extra_compile_flags and link extra_link_flags from a CrossPreset."""
        contribs: list[ToolContribution] = []
        compile_flags = getattr(cross, "extra_compile_flags", ())
        if compile_flags:
            contribs.append(ToolContribution("cc", flags=tuple(compile_flags)))
            contribs.append(ToolContribution("cxx", flags=tuple(compile_flags)))
        link_flags = getattr(cross, "extra_link_flags", ())
        if link_flags:
            contribs.append(ToolContribution("link", flags=tuple(link_flags)))
        return contribs

    @staticmethod
    def _cmd_contributions(cross: Any) -> list[ToolContribution]:
        """Per-tool command overrides from a CrossPreset.

        Reads tool_cmds (keyed by pcons tool name) merged with the
        deprecated env_vars aliases via CrossPreset.resolved_tool_cmds();
        any tool the preset names can be repointed (cc, cxx, link, ar, ...).
        A duck-typed descriptor without that helper supplies plain
        tool_cmds only (env_vars translation lives in CrossPreset).
        """
        resolve = getattr(cross, "resolved_tool_cmds", None)
        if resolve is not None:
            cmds = resolve()
        else:
            cmds = dict(getattr(cross, "tool_cmds", None) or {})
        return [ToolContribution(tool, cmd=cmd) for tool, cmd in sorted(cmds.items())]

    def _sysroot_contributions(self, cross: Any) -> list[ToolContribution]:
        """--sysroot flag from a CrossPreset, on this toolchain's compile
        tools and link."""
        sysroot = getattr(cross, "sysroot", None)
        if not sysroot:
            return []
        flag = f"--sysroot={sysroot}"
        tools = (*self._feature_preset_tools(), "link")
        return [ToolContribution(t, flags=(flag,)) for t in tools]

    def link_needs(
        self,
        target: Target,
        languages: set[str],
        link_language: str,
        env: Environment,
    ) -> LinkNeeds:
        """What this toolchain's objects need from the link, when they're
        objects of *languages* and *link_language*'s driver links: the
        Fortran runtime when a C++ driver links gfortran's objects, say.
        Base: nothing."""
        return LinkNeeds()

    def realize_link_needs(
        self,
        needs: LinkNeeds,
        target: Target,
        existing_flags: Sequence[FlagToken],
        driver: str | None = None,
    ) -> list[FlagToken]:
        """Link flags realizing *needs*' rpaths, objects and console entry
        point, for a link this toolchain's driver runs (libraries and
        their directories reach the link as ordinary requirements).
        *existing_flags* are the link's flags so far. Base: none can be
        realized, so any is an error."""
        if (
            needs.rpaths
            or needs.objects
            or needs.sanitizers
            or needs.console
            or needs.excluded_default_libs
        ):
            raise PconsValueError(
                f"Target '{target.name}': {self.name} can't link in what its "
                f"objects need ({needs})."
            )
        return []

    # =========================================================================
    # Source Handler Methods - Override in subclasses for tool-agnosticism
    # =========================================================================

    def after_resolve(  # noqa: B027
        self,
        project: Any,
        source_obj_by_language: dict[str, list[Any]],
    ) -> None:
        """Optional post-resolution hook, called before command expansion.

        Override to inspect or modify the resolved build graph (e.g.
        Fortran dyndep generation). Base does nothing.

        Args:
            project: The resolved project.
            source_obj_by_language: All compiled (source_path, obj_node)
                pairs, grouped by language name.
        """

    def get_source_handler(self, suffix: str) -> SourceHandler | None:
        """Return handler for a source suffix (".c", ".tex"), or None.

        Override to define what sources this toolchain handles; the
        resolver queries this instead of hardcoding file types.
        """
        return None

    def source_suffixes(self) -> list[str]:
        """Suffixes this toolchain compiles, for error messages.

        There is no registry to read: get_source_handler() is a function, so
        this probes it with the suffixes the toolchain's own builders declare
        plus PROBED_SOURCE_SUFFIXES. Every reported suffix is genuinely
        handled; override for an exhaustive answer.
        """
        candidates: set[str] = set(PROBED_SOURCE_SUFFIXES)
        for tool in self.tools.values():
            for tool_builder in tool.builders().values():
                candidates.update(tool_builder.src_suffixes)
        return sorted(s for s in candidates if self.get_source_handler(s) is not None)

    def setup_group_node(  # noqa: B027 — optional hook, intentionally a no-op
        self, node: Any, target: Target, env: Environment
    ) -> None:
        """Augment a grouped (whole-module) compile node. No-op by default.

        Called after the single compile node for a ``group_sources=True``
        handler is created. Override to add per-node template variables
        (``node._build_info["vars"]``), extra outputs, or implicit deps —
        e.g. Swift's ``-module-name`` and ``.swiftmodule`` emission.
        """

    def precompiled_header(
        self, language: str, wrapper: Path
    ) -> PrecompiledHeader | None:
        """How this toolchain precompiles the header *wrapper*, an absolute
        path, for *language* ("c", "cxx"), and how a compile uses it. Base:
        it doesn't, and the target's headers are left out."""
        return None

    def get_auxiliary_input_handler(self, suffix: str) -> AuxiliaryInputHandler | None:
        """Return handler for an auxiliary input suffix (".def"), or None.

        Auxiliary inputs are passed directly to a downstream tool with
        specific flags rather than compiled to object files.
        """
        return None

    def get_object_suffix(self) -> str:
        """Return the object file suffix (".o", ".obj"). Default ".o"."""
        return ".o"

    def get_archiver_tool_name(self) -> str:
        """Return the archiver tool name ("ar" for GCC, "lib" for MSVC)."""
        return "ar"

    def get_output_prefix(
        self, target_type: str, target: Platform | None = None
    ) -> str:
        """Return the default output filename prefix for a target type.

        Override in subclasses for platform/toolchain-specific naming.
        Default is "lib" for libraries, "" for programs.

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for, usually ``env.target``. None
                means the build machine, which is what a caller with no
                environment in reach can honestly say.
        """
        from pcons.configure.platform import get_platform

        plat = target or get_platform()
        if target_type == "static_library":
            return plat.static_lib_prefix
        elif target_type == "shared_library":
            return plat.shared_lib_prefix
        return ""

    def get_output_suffix(
        self, target_type: str, target: Platform | None = None
    ) -> str:
        """Return the default output filename suffix for a target type.

        Override in subclasses for platform/toolchain-specific naming.

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for, usually ``env.target``. None
                means the build machine.
        """
        from pcons.configure.platform import get_platform

        plat = target or get_platform()
        if target_type == "static_library":
            return plat.static_lib_suffix
        elif target_type == "shared_library":
            return plat.shared_lib_suffix
        return plat.exe_suffix

    def get_import_library_name(
        self, shared_library_name: str, target: Platform | None = None
    ) -> str | None:
        """Return the import library this link writes, or None if it writes none.

        Base: None. A GNU-style link writes no import library whatever it
        targets — ld links a DLL directly, and nothing on its command line
        asks for one. MSVC-compatible toolchains override this.

        Args:
            shared_library_name: The shared library's filename, as
                get_output_prefix/get_output_suffix named it.
            target: Platform being built for, usually ``env.target``. None
                means the build machine.
        """
        return None

    def get_install_dir(self, target_type: str, target: Platform | None = None) -> str:
        """Return the conventional install subdirectory for a target type.

        The convention follows the platform being built for:

        - programs go in ``bin``
        - static libraries (and archives) go in ``lib``
        - shared libraries go in ``bin`` when the toolchain produces Windows
          DLLs (a ``.dll`` must sit next to the executable that loads it), and
          in ``lib`` otherwise (ELF ``.so`` / Mach-O ``.dylib``).

        Override in subclasses for non-standard layouts (e.g. ``lib64``).

        Args:
            target_type: "program", "static_library", "shared_library", ...
            target: Platform being built for, usually ``env.target``. None
                means the build machine, so a cross-built DLL only lands in
                ``bin`` when the caller says what it is building for.
        """
        if target_type == "program":
            return "bin"
        if target_type == "shared_library":
            if self.get_output_suffix("shared_library", target) == ".dll":
                return "bin"
            return "lib"
        # static_library and anything else (archives, data) default to lib.
        return "lib"

    def _affixed_name(self, name: str, target_type: str) -> str:
        return affix_filename(
            name,
            self.get_output_prefix(target_type),
            self.get_output_suffix(target_type),
        )

    def get_static_library_name(self, name: str) -> str:
        """Return filename for a static library."""
        return self._affixed_name(name, "static_library")

    def get_shared_library_name(self, name: str) -> str:
        """Return filename for a shared library."""
        return self._affixed_name(name, "shared_library")

    def get_program_name(self, name: str) -> str:
        """Return filename for a program."""
        return self._affixed_name(name, "program")

    def get_compile_flags_for_target_type(
        self,
        target_type: str,
        env: Environment | None = None,
        *,
        pic: bool | None = None,
    ) -> list[str]:
        """Return additional compile flags for a target type (e.g. -fPIC for
        libraries on Linux), for the platform *env* builds for. Base: none."""
        return []

    def link_group_tokens(
        self, archives: Sequence[FlagToken], env: Environment | None = None
    ) -> list[FlagToken] | None:
        """Archives in a link cycle stay plain link inputs. Base: None."""
        return None

    def whole_archive_tokens(
        self, archive: PathToken, env: Environment | None = None
    ) -> list[FlagToken] | None:
        """No known way to link a whole archive. Base: None."""
        return None

    def _write_link_input(self, target: Target, suffix: str, text: str) -> Path:
        """Write a per-target file the link step reads, at configure time.

        In the target's own object directory, which is unique by
        construction, so two variants of one target, or a program and a
        library of one name, don't share it. ``write_file`` registers it
        with the project, so the link depends on it and reruns when its
        content changes.
        """
        from pcons.configure.config_file import write_file
        from pcons.tools.compile_link import object_dir_name

        directory = Path(target.build_dir) / object_dir_name(target)
        return write_file(directory / f"{target.name}{suffix}", text)

    def _link_input_token(
        self, target: Target, suffix: str, text: str, prefix: str
    ) -> PathToken:
        """A ``_write_link_input`` file as a link flag, whose path the
        generator writes as the link command sees it."""
        path = self._write_link_input(target, suffix, text)
        return PathToken(prefix=prefix, path=path, path_type="project")

    def get_link_flags_for_target(
        self,
        target: Target,
        output_name: str,
        existing_flags: Sequence[FlagToken],
    ) -> list[FlagToken]:
        """Return additional target-specific link flags (e.g. install_name,
        SONAME). *existing_flags* lets subclasses skip defaults the user
        already overrode. Base: none.

        A flag carrying something target-specific should say so with a marker
        (``TargetPath(basename=True)``) rather than formatting the value into
        the string: rules are keyed on their command text, so a formatted
        value gives every target a rule of its own.
        """
        return []

    def get_separated_arg_flags(self) -> frozenset[str]:
        """Return flags whose argument is a separate token. Base: none."""
        return frozenset()

    # Flags whose argument is a path: those this toolchain's compilers
    # read, and those its linkers (LINK_TOOLS) read.
    COMPILE_PATH_FLAGS: ClassVar[frozenset[str]] = frozenset()
    LINK_PATH_FLAGS: ClassVar[frozenset[str]] = frozenset()
    LINK_TOOLS: ClassVar[frozenset[str]] = frozenset({"link"})

    def get_path_flags(self, tool: str) -> frozenset[str]:
        """Return flags whose argument is a path, on *tool*'s command line:
        none for the archiver or a tool this toolchain doesn't have, the
        linker's for a link tool, and the compilers' for the rest."""
        if tool not in self._tools or tool == self.get_archiver_tool_name():
            return frozenset()
        if tool in self.LINK_TOOLS:
            return self.LINK_PATH_FLAGS
        return self.COMPILE_PATH_FLAGS

    def compile_link_context_class(self) -> type[CompileLinkContext]:
        """Return the CompileLinkContext subclass used for compile/link commands.

        The context class controls how flags and library names are formatted
        for this toolchain's tools. The GNU-style default passes library
        names through unchanged (``-lfoo`` is built by the command template);
        MSVC-compatible toolchains override this to format ``foo.lib``.
        """
        from pcons.toolchains.build_context import CompileLinkContext

        return CompileLinkContext

    def __repr__(self) -> str:
        tools = ", ".join(self._tools.keys())
        return f"{self.__class__.__name__}({self.name!r}, tools=[{tools}])"
