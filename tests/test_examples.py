# SPDX-License-Identifier: MIT
"""Test runner for example projects.

Discovers and runs all example projects in examples/.
Each example is a self-contained project that serves as both
a test and documentation for users.

Examples are run through the CLI (python -m pcons).
"""

from __future__ import annotations

import fnmatch
import functools
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from tests.support import USER_TOOL_ENV, qt_runtime_env, subprocess_env

# Try to import tomllib (Python 3.11+) or tomli as fallback
try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore[import-not-found]
    except ImportError:
        tomllib = None  # type: ignore[assignment]


EXAMPLES_DIR = Path(__file__).parent.parent / "examples"
IS_WINDOWS = platform.system().lower() == "windows"


def _find_ninja() -> list[str] | None:
    """Find a working ninja command, trying PATH then uvx."""
    if shutil.which("ninja") is not None:
        return ["ninja"]
    if shutil.which("uvx") is not None:
        return ["uvx", "ninja"]
    return None


# Generators to test
# xcode generator works on all platforms but xcodebuild only runs on macOS
GENERATORS = ["ninja", "make", "xcode"]


def adapt_path_for_windows(path: str, gcc_toolchain: bool = False) -> str:
    """Adapt a Unix-style path for Windows.

    Converts:
        ./build/program -> build\\program.exe
        build/file.o -> build\\file.obj (not with gcc_toolchain==True, as GCC on Windows still uses .o)
        build/libfoo.a -> build\\foo.lib
        build/libfoo.so -> build\\foo.dll
        build/program (no extension) -> build\\program.exe
    """
    # Convert forward slashes to backslashes
    path = path.replace("/", "\\")

    # Remove leading .\
    if path.startswith(".\\"):
        path = path[2:]

    if path.endswith("EXT}"):
        # Don't adapt if extension variables are used, as they will be substituted later
        return path

    # Convert extensions
    if path.endswith(".o") and not gcc_toolchain:
        path = path[:-2] + ".obj"
    elif path.endswith(".a"):
        # Convert libfoo.a to foo.lib
        import re

        path = re.sub(r"(^|\\)lib([^\\]+)\.a$", r"\1\2.lib", path)
        if path.endswith(".a"):  # Didn't match lib prefix
            path = path[:-2] + ".lib"
    elif path.endswith(".so"):
        # Convert libfoo.so to foo.dll
        import re

        path = re.sub(r"(^|\\)lib([^\\]+)\.so$", r"\1\2.dll", path)
        if path.endswith(".so"):  # Didn't match lib prefix
            path = path[:-3] + ".dll"

    # Add .exe to executables: extensionless files under a build directory.
    # "build" or any "build-*" variant — a sibling project's directory
    # (66_multi_project's build-host) holds executables just the same.
    import re

    if re.search(r"(^|\\)build[^\\]*\\", path):
        parts = path.rsplit("\\", 1)
        if len(parts) == 2 and "." not in parts[1]:
            path = path + ".exe"

    return path


def adapt_command_for_windows(cmd: str) -> str:
    """Adapt a Unix-style command for Windows.

    Converts:
        cat file -> type file
        ./build/program -> build\\program.exe
    """
    # Convert cat to type
    if cmd.startswith("cat "):
        cmd = "type " + cmd[4:].replace("/", "\\")
    elif not cmd.startswith('"'):
        # Just adapt the path portion. A quoted first token is already a real
        # path for this platform -- ${PCONS} is the one that produces one -- and
        # splitting on whitespace would break it apart.
        parts = cmd.split(maxsplit=1)
        if parts:
            parts[0] = adapt_path_for_windows(parts[0])
            cmd = " ".join(parts)

    return cmd


def parse_ninja_output(output: str) -> tuple[list[str], bool]:
    """Parse ninja output to extract rebuilt targets.

    Returns:
        Tuple of (list of rebuilt target paths, is_no_work)
    """
    # Check for "ninja: no work to do."
    is_no_work = "ninja: no work to do." in output

    # Extract targets from lines like "[1/2] RULE target_path"
    # The format is: [N/M] RULE_NAME target_path
    rebuilt_targets: list[str] = []
    for line in output.splitlines():
        line = line.strip()
        # Match lines starting with [N/M]
        if line.startswith("[") and "]" in line:
            # Extract everything after the bracket
            rest = line.split("]", 1)[1].strip()
            # Split into rule name and target path
            parts = rest.split(maxsplit=1)
            if len(parts) >= 2:
                target_path = parts[1]
                rebuilt_targets.append(target_path)

    return rebuilt_targets, is_no_work


def _build_dir_mtimes(build_dir: Path) -> dict[str, int]:
    """Each file under *build_dir* by its path relative to it, with its
    modification time."""
    return {
        path.relative_to(build_dir).as_posix(): path.stat().st_mtime_ns
        for path in build_dir.rglob("*")
        if path.is_file()
    }


def run_rebuild_test(
    work_dir: Path,
    build_dir: Path,
    rebuild_config: dict[str, Any],
    toolchain: str | None = None,
    generator: str = "ninja",
) -> None:
    """Run a single rebuild test scenario.

    Args:
        work_dir: Example directory
        build_dir: Build output directory
        rebuild_config: Dict with keys like 'description', 'touch', 'write',
                       'create', 'remove', 'expect_rebuild', 'expect_no_rebuild', 'expect_no_work',
                       'run', 'expect_stdout', 'expect_returncode'
        toolchain: Optional toolchain name (used for platform path adaptation)
        generator: "ninja" or "make", the build files to rebuild with
    """
    description = rebuild_config.get("description", "unnamed rebuild test")

    # 0. Rewrite sources if 'write' specified
    for rel, content in rebuild_config.get("write", {}).items():
        target = work_dir / rel
        if not target.exists():
            pytest.fail(f"Rebuild test '{description}': write target not found: {rel}")
        target.write_text(content, encoding="utf-8")

    # A new file, or one taken away, which pcons never saw: only ninja runs.
    for rel, content in rebuild_config.get("create", {}).items():
        target = work_dir / rel
        if target.exists():
            pytest.fail(f"Rebuild test '{description}': create target exists: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    for rel in rebuild_config.get("remove", []):
        target = work_dir / rel
        if not target.is_file():
            pytest.fail(f"Rebuild test '{description}': remove target not found: {rel}")
        target.unlink()

    # 1. Touch file if 'touch' specified
    touch_file = rebuild_config.get("touch")
    if touch_file:
        touch_path = work_dir / touch_file
        if not touch_path.exists():
            pytest.fail(
                f"Rebuild test '{description}': touch file not found: {touch_file}"
            )
        if generator == "make":
            # make may compare whole seconds (GNU make 3.81, macOS's), so a
            # file touched in the second the build ended looks no newer.
            time.sleep(1.1)
        touch_path.touch()

    # 2. Rebuild, and 3. find what was rebuilt
    if generator == "make":
        # make names no targets as ninja does: what it rebuilt is what changed.
        before = _build_dir_mtimes(build_dir)
        command = ["make", "-C", str(build_dir)]
    else:
        ninja_cmd = _find_ninja()
        assert ninja_cmd is not None, "ninja not available"
        command = [*ninja_cmd, "-C", str(build_dir)]
    result = subprocess.run(
        command, cwd=work_dir, capture_output=True, text=True, timeout=120
    )

    if result.returncode != 0:
        print(f"{generator} stdout:\n{result.stdout}")
        print(f"{generator} stderr:\n{result.stderr}")
        pytest.fail(
            f"Rebuild test '{description}': {generator} failed with code "
            f"{result.returncode}"
        )

    if generator == "make":
        after = _build_dir_mtimes(build_dir)
        rebuilt_targets = sorted(p for p, t in after.items() if before.get(p) != t)
        is_no_work = not rebuilt_targets
    else:
        rebuilt_targets, is_no_work = parse_ninja_output(result.stdout)

    # 4. Verify expectations
    # If expect_no_work: verify no_work is True
    if rebuild_config.get("expect_no_work"):
        if not is_no_work:
            pytest.fail(
                f"Rebuild test '{description}': expected no work, "
                f"but ninja rebuilt: {rebuilt_targets}"
            )

    # Adapt expected paths for the current platform
    gcc_tc = toolchain == "gcc"

    def _adapt(p: str) -> str:
        if not IS_WINDOWS:
            return p
        adapted = adapt_path_for_windows(p, gcc_toolchain=gcc_tc)
        # Rebuild paths are build-dir-relative bare names (e.g. "hello");
        # adapt_path_for_windows only adds .exe for build/-prefixed paths.
        if "\\" not in adapted and "." not in adapted and adapted:
            adapted += ".exe"
        return adapted

    # If expect_rebuild: verify each target was rebuilt
    expect_rebuild = [_adapt(p) for p in rebuild_config.get("expect_rebuild", [])]
    for expected in expect_rebuild:
        found = any(fnmatch.fnmatch(target, expected) for target in rebuilt_targets)
        if not found:
            pytest.fail(
                f"Rebuild test '{description}': expected '{expected}' to be rebuilt, "
                f"but rebuilt targets were: {rebuilt_targets}"
            )

    # If expect_no_rebuild: verify each target was NOT rebuilt
    expect_no_rebuild = [_adapt(p) for p in rebuild_config.get("expect_no_rebuild", [])]
    for not_expected in expect_no_rebuild:
        found = any(fnmatch.fnmatch(target, not_expected) for target in rebuilt_targets)
        if found:
            pytest.fail(
                f"Rebuild test '{description}': expected '{not_expected}' NOT to be rebuilt, "
                f"but it was in rebuilt targets: {rebuilt_targets}"
            )

    # 5. Run a command against what the rebuild produced
    run_cmd = rebuild_config.get("run")
    if run_cmd:
        run_cmd = _substitute_variables(run_cmd)
        if IS_WINDOWS:
            run_cmd = adapt_command_for_windows(run_cmd)
        first = run_cmd.split()[0]
        cmd_path = work_dir / first
        if cmd_path.exists():
            run_cmd = str(cmd_path) + run_cmd[len(first) :]
        run = subprocess.run(
            run_cmd,
            shell=True,
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=rebuild_config.get("timeout", 30),
        )
        expected_code = rebuild_config.get("expect_returncode", 0)
        if run.returncode != expected_code:
            print(f"Command stdout:\n{run.stdout}")
            print(f"Command stderr:\n{run.stderr}")
            pytest.fail(
                f"Rebuild test '{description}': '{run_cmd}' returned "
                f"{run.returncode}, expected {expected_code}"
            )
        expect_stdout = rebuild_config.get("expect_stdout")
        if expect_stdout is not None and expect_stdout not in run.stdout:
            pytest.fail(
                f"Rebuild test '{description}': expected '{expect_stdout}' in "
                f"stdout, got:\n{run.stdout}"
            )


def discover_examples() -> list[Path]:
    """Discover all example directories that have a pcons-build.py and test.toml."""
    examples = []
    if not EXAMPLES_DIR.exists():
        return examples

    for item in sorted(EXAMPLES_DIR.iterdir()):
        if (
            item.is_dir()
            and (item / "pcons-build.py").exists()
            and (item / "test.toml").exists()
        ):
            examples.append(item)

    return examples


# Keys recognized at the top level of test.toml.
_TOP_LEVEL_KEYS = {"test", "skip", "toolchains", "verify", "rebuild"}

# Keys recognized one level down, inside each known top-level table. Some
# support a platform-specific `<key>_<platform>` override (see
# get_platform_value()); those are listed separately so the suffixed form is
# accepted too.
_TEST_SECTION_KEYS = {
    "description",
    "build_command",
    "configure_twice",
    "variants",
    "timeout",
    "build_timeout",
    "generator",
    "standalone_subdirs",
}
_TEST_SECTION_PLATFORM_KEYS = {
    "expected_outputs",
    "expected_install_outputs",
    "build_targets",
    "toolchains",
    "toolchain",
}
_SKIP_SECTION_KEYS = {
    "platforms",
    "requires",
    "require_commands",
    "require_succeeds",
    "requires_toolchains",
    "requires_any",
    "require_env",
    "requires_cxx_modules",
    "requires_cxx_std_module",
    "require_qt",
    "require_qt_modules",
    "require_qt_tools",
    "require_qt_version",
    "generators",
    "rebuild_on_windows",
    "nested",
}
_VERIFY_SECTION_PLATFORM_KEYS = {"commands"}
_TOOLCHAINS_SECTION_KEYS = {"linux", "darwin", "windows"}
# Keys recognized in each entry of [[verify.commands]] and [[rebuild]].
_VERIFY_COMMAND_KEYS = {
    "run",
    "expect_returncode",
    "expect_stdout",
    "expect_file",
    "expect_content",
    "timeout",
}
_REBUILD_ENTRY_KEYS = {
    "description",
    # The generators whose builds this step checks: ["ninja"] unless it says.
    "generators",
    "touch",
    "write",
    "create",
    "remove",
    "expect_no_work",
    "expect_rebuild",
    "expect_no_rebuild",
    "run",
    "expect_returncode",
    "expect_stdout",
    "timeout",
}

_PLATFORM_SUFFIXES = ("windows", "darwin", "linux")


def _validate_known_keys(
    test_toml: Path,
    section: str,
    table: dict[str, Any],
    allowed: set[str],
    platform_aware: set[str] = frozenset(),
) -> None:
    """Raise if `table` has keys outside `allowed`/`platform_aware` (+ its
    `_<platform>` suffixed forms).

    A misnamed key (e.g. `test.expected_output` instead of the recognized
    `test.expected_outputs`) otherwise silently disables the check it was
    meant to enable — the build still passes, just with less coverage than
    the author intended. Failing loudly on an unknown key catches the typo
    instead.
    """
    unknown = [
        key
        for key in table
        if key not in allowed
        and key not in platform_aware
        and not any(
            key == f"{base}_{p}" for base in platform_aware for p in _PLATFORM_SUFFIXES
        )
    ]
    if unknown:
        raise ValueError(
            f"{test_toml}: unknown key(s) in [{section}]: {', '.join(sorted(unknown))}"
        )


def load_test_config(example_dir: Path) -> dict[str, Any]:
    """Load test.toml configuration.

    Validates that only recognized keys are present (see `_validate_known_keys`)
    so a misnamed key fails the test run loudly instead of silently disabling
    the verification it was meant to enable.
    """
    if tomllib is None:
        pytest.skip("tomllib/tomli not available")

    config_file = example_dir / "test.toml"
    with open(config_file, "rb") as f:
        config = tomllib.load(f)

    _validate_known_keys(config_file, "top level", config, _TOP_LEVEL_KEYS)
    if "test" in config:
        _validate_known_keys(
            config_file,
            "test",
            config["test"],
            _TEST_SECTION_KEYS,
            _TEST_SECTION_PLATFORM_KEYS,
        )
    if "skip" in config:
        _validate_known_keys(config_file, "skip", config["skip"], _SKIP_SECTION_KEYS)
    if "verify" in config:
        _validate_known_keys(
            config_file,
            "verify",
            config["verify"],
            set(),
            _VERIFY_SECTION_PLATFORM_KEYS,
        )
        for section, commands in config["verify"].items():
            for i, cmd in enumerate(commands):
                _validate_known_keys(
                    config_file, f"verify.{section}][{i}", cmd, _VERIFY_COMMAND_KEYS
                )
                if not cmd.get("run"):
                    raise ValueError(
                        f"{config_file}: [[verify.{section}]] entry {i} has no "
                        f"'run' command, so it checks nothing."
                    )
    if "toolchains" in config:
        _validate_known_keys(
            config_file, "toolchains", config["toolchains"], _TOOLCHAINS_SECTION_KEYS
        )
    for i, rebuild in enumerate(config.get("rebuild", [])):
        _validate_known_keys(config_file, f"rebuild][{i}", rebuild, _REBUILD_ENTRY_KEYS)

    return config


@functools.cache
def _qt_available() -> str | None:
    """Skip reason when no usable Qt 6 is installed, else None (cached)."""
    from pcons.toolchains.qt.toolchain import _find_tool, _locate_tool_dirs

    if _find_tool("moc", _locate_tool_dirs()) is None:
        return "Qt 6 not found (moc not discoverable via pkg-config or PATH)"
    return None


@functools.cache
def _qt_module_available(module: str) -> bool:
    """Whether one Qt module (e.g. "Qml") is installed (cached)."""
    from pcons.toolchains.qt.finder import qt_module_available

    return qt_module_available(module)


@functools.cache
def _qt_version() -> str | None:
    """The version of the Qt 6 a build would find, or None without one (cached)."""
    from pcons.toolchains.qt.finder import _find_qtpaths_query, _pkgconfig_finder

    finder = _pkgconfig_finder(None)
    if finder.is_available():
        core = finder.find("Qt6Core")
        if core is not None:
            return core.version
    query = _find_qtpaths_query(None)
    return None if query is None else query.get("QT_VERSION")


@functools.cache
def _qt_tool_available(tool: str) -> bool:
    """Whether one Qt tool (e.g. "lrelease") is discoverable (cached)."""
    from pcons.toolchains.qt.toolchain import _find_tool, _locate_tool_dirs

    return _find_tool(tool, _locate_tool_dirs()) is not None


def should_skip(config: dict[str, Any]) -> str | None:
    """Check if this test should be skipped. Returns skip reason or None."""
    skip_config = config.get("skip", {})

    # Check platform
    skip_platforms = skip_config.get("platforms", [])
    current_platform = platform.system().lower()
    if current_platform in [p.lower() for p in skip_platforms]:
        return f"Skipped on {current_platform}"

    # Check required tools (all must be present)
    # "requires" and "require_commands" are aliases
    requires = skip_config.get("requires", []) + skip_config.get("require_commands", [])
    for tool in requires:
        if shutil.which(tool) is None:
            return f"Required tool '{tool}' not found"

    # A tool can be on PATH and still not work: Xcode 26+ ships `xcrun metal`
    # as a stub until the Metal toolchain component is downloaded. Each of
    # these commands must succeed; its own first line of complaint is the
    # reason given.
    for command in skip_config.get("require_succeeds", []):
        argv = shlex.split(command)
        if shutil.which(argv[0]) is None:
            return f"Required tool '{argv[0]}' not found"
        probe = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        if probe.returncode != 0:
            said = (probe.stderr or probe.stdout).strip().splitlines()
            return f"'{command}' failed" + (f": {said[0]}" if said else "")

    # Toolchains that must resolve together, as the example combines them:
    # the first as an environment's primary, each other one as
    # add_toolchain() would add it beside it (with a compatible ABI).
    if names := skip_config.get("requires_toolchains"):
        if (reason := _toolchains_unavailable(names)) is not None:
            return reason

    # Check requires_any (at least one must be present)
    requires_any = skip_config.get("requires_any", [])
    if requires_any:
        if not any(shutil.which(tool) is not None for tool in requires_any):
            return f"None of required tools found: {', '.join(requires_any)}"

    # Check required environment variables
    require_env = skip_config.get("require_env", [])
    for var in require_env:
        if not os.environ.get(var):
            return f"Required environment variable '{var}' not set"

    # Check for a Qt installation via the real finder (a command-name
    # probe is unreliable: moc lives in libexec, not on PATH, and the
    # qtpaths binary name varies by platform).
    if skip_config.get("require_qt") and _qt_available() is not None:
        return _qt_available()
    for module in skip_config.get("require_qt_modules", []):
        if not _qt_module_available(module):
            return f"Qt module '{module}' not installed"
    for tool in skip_config.get("require_qt_tools", []):
        if not _qt_tool_available(tool):
            return f"Qt tool '{tool}' not installed"
    wanted_qt = skip_config.get("require_qt_version")
    if wanted_qt is not None:
        from pcons.toolchains.qt.finder import _version_satisfies

        found_qt = _qt_version()
        if found_qt is None or not _version_satisfies(found_qt, wanted_qt):
            return f"Qt {wanted_qt} required, found {found_qt or 'none'}"

    def _check_msvc_module_support() -> bool | str:
        """On Windows we expect MSVC (which has its own std-module path).
        There we just check that cl.exe is on PATH.
        """
        if shutil.which("cl.exe") is None and shutil.which("cl") is None:
            return "cl.exe not on PATH — run vcvars64.bat first"

    def _check_libcxx_std_module_support() -> bool | str:
        """Check for libc++ std module support.
        Check clang is on PATH and use internal manifest lookup
        to check for libc++ std module support.
        """
        clang = shutil.which("clang++") or shutil.which("clang")
        if clang is None:
            return "clang not found (needed for libc++ std module check)"
        from pcons.toolchains.llvm import _find_libcxx_modules_manifest

        if _find_libcxx_modules_manifest(clang, []) is None:
            return "libc++.modules.json not found - libc++ std module support requires Homebrew LLVM (macOS) or libc++-dev (Linux)"

    def _check_gcc_std_module_support() -> bool | str:
        """Check for GCC std module support.
        Check g++ is on PATH and use internal source lookup
        to check for GCC std module support.
        """
        gxx = shutil.which("g++")
        if gxx is None:
            return "g++ not found (needed for GCC std module check)"
        from pcons.toolchains.gcc import _find_gcc_std_module_source

        if _find_gcc_std_module_source(gxx, "std", []) is None:
            return "GCC std module support requires GCC 15+ with libstdc++"

    def _check_clang_named_module_support() -> bool | str:
        """Named C++20 modules with clang need clang-scan-deps and clang++.

        Lighter than the std-module check: named modules don't require the
        libc++ std module manifest.
        """
        if shutil.which("clang++") is None and shutil.which("clang") is None:
            return "clang not found (needed for C++ module scanning)"
        if shutil.which("clang-scan-deps") is None:
            return "clang-scan-deps not found (needed to scan C++ modules with clang)"

    def _check_gcc_named_module_support() -> bool | str:
        """Named C++20 modules with GCC need GCC 14+ (it scans via `g++ -E`).

        Older g++ rejects the P1689 scan flags (`-fmodules`,
        `-fdeps-format=p1689r5`), so probe for them and skip if unsupported.
        """
        gxx = shutil.which("g++")
        if gxx is None:
            return "g++ not found (needed for C++ module scanning)"
        try:
            result = subprocess.run(
                [gxx, "-fmodules", "-fdeps-format=p1689r5", "-x", "c++", "-E", "-"],
                input="",
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return "could not probe g++ for C++ module support"
        if "unrecognized command-line option" in result.stderr:
            return "g++ is too old for C++20 named-module scanning (needs GCC 14+)"

    # check for named C++ module support if required by the test config. Unlike
    # std modules, MSVC scans natively (cl.exe /scanDependencies) and GCC scans
    # with g++, so neither needs clang — gate per toolchain accordingly.
    if skip_config.get("requires_cxx_modules"):
        toolchain = config.get("toolchain")
        named_checks = {
            "msvc": _check_msvc_module_support,
            "llvm": _check_clang_named_module_support,
            "gcc": _check_gcc_named_module_support,
        }
        if toolchain is None:
            # No explicit toolchain: assume the platform default (MSVC on
            # Windows, clang on macOS, GCC on Linux) like find_c_toolchain.
            default_check = {
                "windows": _check_msvc_module_support,
                "darwin": _check_clang_named_module_support,
            }.get(current_platform, _check_gcc_named_module_support)
            if (check := default_check()) is not None:
                return check
        else:
            check_fn = named_checks.get(toolchain)
            if check_fn is not None and (check := check_fn()) is not None:
                return check

    # check for C++ std module support if required by the test config
    if skip_config.get("requires_cxx_std_module"):
        toolchain = config.get("toolchain")
        if toolchain is None:
            # toolchain not specified:
            #   - On Windows, assume MSVC
            #   - On MacOs, assume clang
            #   - On Linux, check for gcc then clang
            if current_platform == "windows":
                if (check := _check_msvc_module_support()) is not None:
                    return check
            elif current_platform == "darwin":
                if (check := _check_libcxx_std_module_support()) is not None:
                    return check
            else:  # assume linux
                if (check := _check_gcc_std_module_support()) is not None:
                    return check
                if (check := _check_libcxx_std_module_support()) is not None:
                    return check
        else:
            if toolchain == "msvc":
                if (check := _check_msvc_module_support()) is not None:
                    return check
            elif toolchain == "llvm":
                if (check := _check_libcxx_std_module_support()) is not None:
                    return check
            elif toolchain == "gcc":
                if (check := _check_gcc_std_module_support()) is not None:
                    return check
    return None  # not skipped


def _toolchains_unavailable(names: list[str]) -> str | None:
    """Why *names* can't resolve together, or None if they can.

    Resolved with the tool choices pytest was started with (FC=..., CXX=...),
    which the in-process fixtures otherwise hide.
    """
    from pcons.tools.toolchain import toolchain_registry

    saved = {var: os.environ.get(var) for var in USER_TOOL_ENV}
    os.environ.update(USER_TOOL_ENV)
    try:
        primary = toolchain_registry.resolve(names[0])
        for name in names[1:]:
            toolchain_registry.resolve(name, abi=primary.abi)
    except (RuntimeError, ValueError) as e:
        return f"Toolchains {' + '.join(names)} don't resolve together: {e}"
    finally:
        for var, value in saved.items():
            if value is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = value
    return None


def _toolchain_is_available(toolchain: str, current_platform: str) -> bool:
    """Check whether a requested toolchain is available on this host, and
    not contradicted by the $CC or $CXX pytest was started with."""
    from pcons.configure.compiler_id import compiler_family

    for var in ("CC", "CXX"):
        family = compiler_family(USER_TOOL_ENV[var]) if var in USER_TOOL_ENV else None
        if family is not None and family != toolchain:
            return False

    if toolchain == "msvc":
        return current_platform == "windows" and (
            shutil.which("cl.exe") is not None or shutil.which("cl") is not None
        )

    if toolchain == "llvm":
        clang = shutil.which("clang++") or shutil.which("clang")
        if clang is None:
            return False
        return True

    if toolchain == "gcc":
        gxx = shutil.which("g++")
        if gxx is None:
            return False
        return True

    return False


def get_requested_toolchains(config: dict[str, Any]) -> list[str | None]:
    """Get requested toolchains for the current platform from test config."""
    current_platform = platform.system().lower()
    test_config = config.get("test", {})

    toolchains_table = config.get("toolchains")
    if isinstance(toolchains_table, dict):
        requested_toolchains = toolchains_table.get(current_platform)
    else:
        requested_toolchains = get_platform_value(test_config, "toolchains")

    # Backward-compatible fallback to toolchains_<platform> in [test]
    if requested_toolchains is None:
        requested_toolchains = get_platform_value(test_config, "toolchains")

    if requested_toolchains is None:
        single_toolchain = get_platform_value(test_config, "toolchain")
        return [single_toolchain] if single_toolchain else [None]

    return list(requested_toolchains)


def adapt_outputs_for_generator(
    outputs: list[str], generator: str, project_name: str = ""
) -> list[str]:
    """Adapt expected outputs for the generator being used.

    When testing with make generator, build.ninja should become Makefile.
    When testing with xcode generator:
    - build.ninja becomes <project>.xcodeproj
    - Object files in obj.*/ are skipped (xcode manages intermediates internally)
    - Final products are mapped to build/Build/Products/Release/

    Args:
        outputs: List of expected output paths.
        generator: Generator being used ("ninja", "make", or "xcode").
        project_name: Project name for xcode generator output.

    Returns:
        List of adapted output paths.
    """
    # On macOS plain shared libraries use .dylib regardless of generator, but
    # Python extension modules keep .so (CPython's EXT_SUFFIX is e.g. .cpython-314-darwin.so).
    if platform.system().lower() == "darwin":

        def _is_py_ext(path: str) -> bool:
            base = path.rsplit("/", 1)[-1]
            return any(m in base for m in (".cpython-", ".abi3.", ".pypy"))

        outputs = [
            o[:-3] + ".dylib" if o.endswith(".so") and not _is_py_ext(o) else o
            for o in outputs
        ]

    if generator == "ninja":
        return outputs

    result = []
    for output in outputs:
        # Check for build.ninja with both forward and backslash paths (Windows compat)
        is_build_ninja = (
            output == "build/build.ninja"
            or output == "build\\build.ninja"
            or output.endswith("/build.ninja")
            or output.endswith("\\build.ninja")
        )
        if is_build_ninja:
            if generator == "make":
                result.append(output.replace("build.ninja", "Makefile"))
            elif generator == "xcode":
                # For xcode, replace build.ninja with project.xcodeproj/project.pbxproj
                xcodeproj_name = (
                    f"{project_name}.xcodeproj" if project_name else "project.xcodeproj"
                )
                result.append(
                    output.replace("build.ninja", f"{xcodeproj_name}/project.pbxproj")
                )
        elif generator == "xcode":
            # For xcode, handle different output paths
            # xcodebuild puts outputs in build/Release/ when the xcodeproj
            # is in build/ and xcodebuild runs from the project root
            import re

            # Skip object files - xcode manages intermediates internally
            # Match patterns like build/obj.*/file.o or build/*/file.o
            if output.endswith(".o") or "/obj." in output or "\\obj." in output:
                continue

            # Map final products from build/<name> to build/Release/<name>
            # Handle paths like build/hello, build/debug/variant_demo, etc.
            # Match: build/<something> where <something> has no extension
            match = re.match(r"^build/([^/]+)$", output)
            if match:
                product_name = match.group(1)
                # Skip if it has a file extension (like .a, .dylib)
                if "." not in product_name:
                    result.append(f"build/Release/{product_name}")
                    continue

            # Handle build/<subdir>/<name> patterns (like build/debug/variant_demo)
            match = re.match(r"^build/([^/]+)/([^/]+)$", output)
            if match:
                subdir, product_name = match.groups()
                # Skip if subdir looks like an obj directory or has extension
                if not subdir.startswith("obj") and "." not in product_name:
                    result.append(f"build/Release/{product_name}")
                    continue

            # For libraries, map to xcode output location
            if output.endswith(".a") or output.endswith(".dylib"):
                # Extract just the filename and put in Release folder
                filename = output.rsplit("/", 1)[-1]
                result.append(f"build/Release/{filename}")
                continue

            # Keep other paths as-is
            result.append(output)
        else:
            result.append(output)
    return result


def get_platform_value(
    config: dict[str, Any],
    key: str,
    default: Any = None,
    adapt_for_windows: bool = False,
    gcc_toolchain: bool = False,
) -> Any:
    """Get a platform-specific value from config.

    Supports both simple values and platform-specific overrides:
        key = "value"                    # Simple value for all platforms
        key_windows = "windows_value"    # Windows-specific override
        key_linux = "linux_value"        # Linux-specific override
        key_darwin = "macos_value"       # macOS-specific override

    Args:
        config: Configuration dictionary
        key: Key to look up
        default: Default value if key not found
        adapt_for_windows: If True and on Windows without a platform-specific
            override, automatically adapt Unix paths/commands
        gcc_toolchain: If True and using GCC toolchain, apply GCC-specific adaptations
    Returns the platform-specific value if available, otherwise the base value.
    """
    current_platform = platform.system().lower()
    platform_key = f"{key}_{current_platform}"

    # Check for platform-specific override first
    if platform_key in config:
        return config[platform_key]

    # Get base value
    value = config.get(key, default)

    # Optionally adapt for Windows when no override exists
    if adapt_for_windows and IS_WINDOWS and value is not None:
        if isinstance(value, list):
            result = []
            for v in value:
                if isinstance(v, list):
                    # [path, content] pair — adapt only the path (first element)
                    result.append(
                        [adapt_path_for_windows(str(v[0]), gcc_toolchain=gcc_toolchain)]
                        + v[1:]
                    )
                else:
                    result.append(
                        adapt_path_for_windows(str(v), gcc_toolchain=gcc_toolchain)
                    )
            return result
        elif isinstance(value, str):
            return adapt_path_for_windows(value, gcc_toolchain=gcc_toolchain)

    return value


def _patch_pyproject(work_dir: Path) -> None:
    """Inject [tool.uv.sources] into a copied example's pyproject.toml.

    When an example declares pcons as a build-system requirement, uv would
    normally fetch it from PyPI.  During development pcons.pyproject may not
    yet be published, so we redirect uv to the local checkout by appending a
    [tool.uv.sources] section with an absolute path.  This only affects the
    temporary copy; the original example file is left untouched.
    """
    pyproject_file = work_dir / "pyproject.toml"
    if not pyproject_file.exists() or tomllib is None:
        return

    with open(pyproject_file, "rb") as f:
        data = tomllib.load(f)

    build_requires: list[str] = data.get("build-system", {}).get("requires", [])
    needs_pcons = any(
        req == "pcons" or req.startswith("pcons[") or req.startswith("pcons>=")
        for req in build_requires
    )
    if not needs_pcons:
        return

    # Leave a user-configured pcons source untouched.
    existing_sources = data.get("tool", {}).get("uv", {}).get("sources", {})
    if "pcons" in existing_sources:
        return

    import tomli_w

    pcons_root = Path(__file__).parent.parent
    data.setdefault("tool", {}).setdefault("uv", {}).setdefault("sources", {})[
        "pcons"
    ] = {"path": str(pcons_root)}

    with open(pyproject_file, "wb") as f:
        tomli_w.dump(data, f)


def _run_generate(
    work_dir: Path,
    build_dir: Path,
    generator: str,
    test_config: dict[str, Any],
    variant: str | None = None,
    variables: dict[str, str] | None = None,
) -> None:
    """Run the build script to generate build files.

    Args:
        work_dir: Working directory (copied example).
        build_dir: Base build directory.
        generator: Generator name.
        test_config: Test configuration dict.
        variant: Optional variant name (e.g., "debug", "release").
        variables: Optional build variables (KEY=value) for the build script.
    """
    from pcons import Project

    Project._clear_tree()

    env = subprocess_env(
        **USER_TOOL_ENV,
        PCONS_BUILD_DIR=str(build_dir),
        PCONS_GENERATOR=generator,
    )
    if variant:
        env["PCONS_VARIANT"] = variant

    if test_config.get("build_command"):
        # A bare "pcons" also runs the build tool (ninja); these examples
        # build with something else, and the harness runs their build
        # command itself afterwards.
        cmd = [sys.executable, "-m", "pcons", "generate"]
    else:
        cmd = [sys.executable, "-m", "pcons"]
    if variables:
        cmd.extend([f"{k}={v}" for k, v in variables.items()])
    what = "pcons"

    timeout = test_config.get("timeout", 60)
    result = subprocess.run(
        cmd,
        cwd=work_dir,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    if result.returncode != 0:
        print(f"{what} stdout:\n{result.stdout}")
        print(f"{what} stderr:\n{result.stderr}")
        variant_msg = f" (variant={variant})" if variant else ""
        pytest.fail(f"{what} failed with code {result.returncode}{variant_msg}")
    smells = [
        line
        for line in (result.stdout + result.stderr).splitlines()
        if any(smell in line for smell in _COMMAND_SMELLS)
    ]
    if smells:
        pytest.fail(
            "the build worked, but a command was written badly:\n" + "\n".join(smells)
        )


#: Build output that means pcons wrote a command badly, though it ran: a
#: repeated rpath (ld64 warns), a path that ties build.ninja to this tree.
_COMMAND_SMELLS = ("duplicate -rpath", "not relocatable")

_variable_expr = re.compile(r"\$\{([^}]+)\}")


def _check_standalone_subdirs(
    work_dir: Path, subdirs: list[str], test_config: dict[str, Any]
) -> None:
    """Build each listed subdirectory on its own, as well as embedded.

    A library's ``pcons-build.py`` is meant to work both ways: run directly,
    and pulled in by a parent via ``add_subdirectory()``. Only the embedded
    path gets exercised by the normal example run, so composability can break
    without any test noticing. Listing the subdirectory in
    ``test.standalone_subdirs`` builds it the other way too.
    """
    ninja_cmd_base = _find_ninja()
    if ninja_cmd_base is None:
        pytest.skip("ninja not available")

    for subdir in subdirs:
        sub_work = work_dir / subdir
        assert (sub_work / "pcons-build.py").exists(), (
            f"standalone_subdirs lists '{subdir}', which has no pcons-build.py"
        )
        sub_build = sub_work / "build-standalone"
        _run_generate(sub_work, sub_build, "ninja", test_config)

        assert (sub_build / "build.ninja").exists(), (
            f"'{subdir}' generated no build.ninja when built standalone"
        )
        result = subprocess.run(
            [*ninja_cmd_base, "-C", str(sub_build)],
            cwd=sub_work,
            capture_output=True,
            text=True,
            timeout=test_config.get("build_timeout", 120),
        )
        if result.returncode != 0:
            print(f"Standalone stdout:\n{result.stdout}")
            print(f"Standalone stderr:\n{result.stderr}")
            pytest.fail(
                f"'{subdir}' builds as a subdirectory but fails standalone "
                f"(exit {result.returncode}). Its script likely depends on "
                f"being embedded, or on paths that only resolve one way."
            )


def _check_configure_twice(
    work_dir: Path,
    build_dir: Path,
    generator: str,
    test_config: dict[str, Any],
    variants: list[str | None],
    variables: dict[str, str],
    variant_build_dirs: list[Path],
) -> None:
    """Configure again, and require the build to stay up to date.

    Nothing changed between the two runs, so the second must reach the same
    answers as the first and write the same build files. Whatever a configure
    carries over from the last one -- the C++ module scan cache above all --
    is exercised here rather than only in tests that stub the compiler out. A
    stale answer, or a byte that differs, shows up as work for ninja to do.
    """
    ninja_cmd_base = _find_ninja()
    if ninja_cmd_base is None:
        pytest.skip("ninja not available")

    for variant in variants:
        _run_generate(
            work_dir,
            build_dir,
            generator,
            test_config,
            variant,
            variables=variables,
        )

    for vbd in variant_build_dirs:
        result = subprocess.run(
            [*ninja_cmd_base, "-C", str(vbd), "-n"],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=test_config.get("build_timeout", 120),
        )
        if result.returncode != 0:
            print(f"Ninja stdout:\n{result.stdout}")
            print(f"Ninja stderr:\n{result.stderr}")
            pytest.fail(f"ninja failed after a second configure ({result.returncode})")
        if "no work to do" not in result.stdout:
            pytest.fail(
                "A second configure left work to do, so it did not reproduce "
                f"the first one's build files:\n{result.stdout}"
            )


def _example_template_vars() -> dict[str, str]:
    """Platform-derived substitutions for ``${...}`` placeholders in test.toml."""
    from pcons.configure.platform import get_platform

    plat = get_platform()
    # Shared libraries install next to executables on DLL platforms (Windows),
    # matching Toolchain.get_install_dir("shared_library").
    shared_install_dir = "bin" if plat.shared_lib_suffix == ".dll" else "lib"
    return {
        # The pcons under test, as a shell command. Quoted because an
        # interpreter path may contain spaces, and `-m pcons` rather than a
        # `pcons` console script so a verify command reaches this checkout
        # instead of whatever happens to be on PATH.
        "PCONS": f'"{sys.executable}" -m pcons',
        "BINARY_EXT": plat.exe_suffix,
        "LIBRARY_EXT": plat.shared_lib_suffix,
        "ARCHIVE_EXT": plat.static_lib_suffix,
        "LIBRARY_PREFIX": plat.shared_lib_prefix,
        "BINARY_INSTALL_DIR": "bin",
        "LIBRARY_INSTALL_DIR": shared_install_dir,
        "ARCHIVE_INSTALL_DIR": "lib",
    }


def _substitute_variables(path: str) -> str:
    """Substitute ``${VAR}`` platform-derived placeholders in a string."""
    table = _example_template_vars()

    def replacer(match: re.Match) -> str:
        var_name = match.group(1)
        if var_name not in table:
            raise KeyError(
                f"Unknown test.toml template variable: ${{{var_name}}}. "
                f"Known: {', '.join(sorted(table))}"
            )
        return table[var_name]

    return _variable_expr.sub(replacer, path)


def run_example(
    example_dir: Path,
    tmp_path: Path,
    generator: str = "ninja",
    toolchain: str | None = None,
) -> None:
    """Run a single example project.

    Args:
        example_dir: Path to the example directory
        tmp_path: Temporary directory for test isolation
        generator: Which generator to use:
            - "ninja": Generate build.ninja
            - "make": Generate Makefile
        toolchain: Optional toolchain name to pass as TOOLCHAIN build variable.
    """
    config = load_test_config(example_dir)
    config["toolchain"] = toolchain
    test_config = config.get("test", {})

    # Check skip conditions
    skip_reason = should_skip(config)
    if skip_reason:
        pytest.skip(skip_reason)

    # Check if this generator should be skipped
    skip_config = config.get("skip", {})
    skip_generators = skip_config.get("generators", [])
    if generator in [g.lower() for g in skip_generators]:
        pytest.skip(f"Skipped for {generator} generator")

    # The xcode generator's build step requires xcodebuild.
    if generator == "xcode" and platform.system().lower() != "darwin":
        pytest.skip("The xcode generator's build step requires xcodebuild (macOS only)")

    # Copy example to temp directory (so we don't pollute the source tree).
    # Ignore transient artifacts a local run may have left behind: build output,
    # and especially a stale .venv — copytree dereferences its symlinked
    # interpreter into a real binary copy whose @rpath/../lib no longer resolves,
    # which would break pyproject/venv-based examples (e.g. 50_pyproject).
    work_dir = tmp_path / example_dir.name
    shutil.copytree(
        example_dir,
        work_dir,
        ignore=shutil.ignore_patterns(
            "build",
            "compile_commands.json",
            ".venv",
            "dist",
            "__pycache__",
            "*.egg-info",
        ),
    )

    # If the example uses pcons as a PEP 517 build backend, inject a
    # [tool.uv.sources] override pointing to the local pcons checkout so
    # that `uv sync` (with isolation) installs the dev version rather than
    # falling back to PyPI (which may not yet have the pcons.pyproject module).
    _patch_pyproject(work_dir)

    build_dir = work_dir / "build"
    build_dir.mkdir(exist_ok=True)

    # Check for variants (CMake-style: run the script once per variant)
    variants = test_config.get("variants", [None])
    current_platform = platform.system().lower()

    if toolchain is not None and not _toolchain_is_available(
        toolchain, current_platform
    ):
        pytest.skip(
            f"Requested toolchain '{toolchain}' is not available on this host,"
            " or $CC or $CXX chooses another"
        )

    build_dir.mkdir(parents=True, exist_ok=True)
    tc_vars = {"TOOLCHAIN": toolchain} if toolchain else {}

    # Check expected install outputs exist (auto-adapts for Windows if no override)
    expected_install_outputs = get_platform_value(
        test_config, "expected_install_outputs", [], adapt_for_windows=True
    )

    build_targets = get_platform_value(test_config, "build_targets", [])

    install_prefix = None
    if generator != "xcode":
        if expected_install_outputs:
            if "install" not in build_targets:
                build_targets.append("install")

            install_prefix = tempfile.TemporaryDirectory()
            tc_vars["PCONS_INSTALL_PREFIX"] = install_prefix.name

    for variant in variants:
        _run_generate(
            work_dir,
            build_dir,
            generator,
            test_config,
            variant,
            variables=tc_vars,
        )

    # For variant builds, collect all variant build dirs for the build step
    variant_build_dirs = (
        [work_dir / "build" / v for v in variants if v is not None]
        if any(v is not None for v in variants)
        else [build_dir]
    )

    # Check for custom build command or use appropriate build tool
    build_command = test_config.get("build_command")
    build_timeout = test_config.get("build_timeout", 120)

    if build_command:
        # Custom build command (e.g., "make -C build")
        # Check for required tool (first word of command)
        build_tool = build_command.split()[0]
        if shutil.which(build_tool) is None:
            pytest.skip(f"{build_tool} not available")

        result = subprocess.run(
            build_command,
            shell=True,
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=build_timeout,
        )

        if result.returncode != 0:
            print(f"Build stdout:\n{result.stdout}")
            print(f"Build stderr:\n{result.stderr}")
            pytest.fail(f"Build command failed with code {result.returncode}")
    elif generator == "ninja":
        ninja_cmd_base = _find_ninja()
        if ninja_cmd_base is None:
            pytest.skip("ninja not available")

        for vbd in variant_build_dirs:
            ninja_file = vbd / "build.ninja"
            if not ninja_file.exists():
                pytest.fail(f"build.ninja not generated in {vbd}")

            ninja_cmd = [*ninja_cmd_base, "-C", str(vbd)] + build_targets
            result = subprocess.run(
                ninja_cmd,
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=build_timeout,
            )

            if result.returncode != 0:
                print(f"Ninja stdout:\n{result.stdout}")
                print(f"Ninja stderr:\n{result.stderr}")
                print(f"build.ninja contents:\n{ninja_file.read_text()}")
                pytest.fail(f"ninja failed with code {result.returncode}")
    elif generator == "make":
        if shutil.which("make") is None:
            pytest.skip("make not available")

        for vbd in variant_build_dirs:
            makefile = vbd / "Makefile"
            if not makefile.exists():
                pytest.fail(f"Makefile not generated in {vbd}")

            make_cmd = ["make", "-C", str(vbd)] + build_targets
            result = subprocess.run(
                make_cmd,
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=build_timeout,
            )

            if result.returncode != 0:
                print(f"Make stdout:\n{result.stdout}")
                print(f"Make stderr:\n{result.stderr}")
                print(f"Makefile contents:\n{makefile.read_text()}")
                pytest.fail(f"make failed with code {result.returncode}")
    elif generator == "xcode":
        # Use xcodebuild (macOS only)
        # Find the .xcodeproj in the build directory
        xcodeproj_files = list(build_dir.glob("*.xcodeproj"))
        if not xcodeproj_files:
            pytest.fail(f"No .xcodeproj generated in {build_dir}")

        xcodeproj = xcodeproj_files[0]

        if shutil.which("xcodebuild") is None:
            pytest.skip("xcodebuild not available (macOS only)")

        # Run xcodebuild
        result = subprocess.run(
            [
                "xcodebuild",
                "-project",
                str(xcodeproj),
                "-configuration",
                "Release",
                "CODE_SIGNING_ALLOWED=NO",  # avoid keychain prompts in CI/tests
            ],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=180,  # xcodebuild can be slow
        )

        if result.returncode != 0:
            print(f"xcodebuild stdout:\n{result.stdout}")
            print(f"xcodebuild stderr:\n{result.stderr}")
            pytest.fail(f"xcodebuild failed with code {result.returncode}")

    # Any library subdirectory that claims to build standalone must do so.
    standalone_subdirs = test_config.get("standalone_subdirs", [])
    if standalone_subdirs and generator == "ninja":
        _check_standalone_subdirs(work_dir, standalone_subdirs, test_config)

    # Check expected outputs exist (auto-adapts for Windows if no override)
    expected_outputs = get_platform_value(
        test_config,
        "expected_outputs",
        [],
        adapt_for_windows=True,
        gcc_toolchain=toolchain == "gcc",
    )
    # Adapt expected outputs for the generator being used
    # For xcode, get project name from any generated .xcodeproj
    project_name = ""
    if generator == "xcode":
        xcodeproj_files = list(build_dir.glob("*.xcodeproj"))
        if xcodeproj_files:
            # Extract name from "foo.xcodeproj" -> "foo"
            project_name = xcodeproj_files[0].stem
    expected_outputs = adapt_outputs_for_generator(
        expected_outputs, generator, project_name
    )
    for output in expected_outputs:
        output = _substitute_variables(output)
        if "*" in output:
            # Handle wildcard outputs (e.g., build/*.o)
            matches = list(work_dir.glob(output))
            if not matches:
                pytest.fail(f"Expected output not found: {output} (no matches)")
        else:
            output_path = work_dir / output
            if not output_path.exists():
                pytest.fail(f"Expected output not found: {output}")

    if generator != "xcode":
        # no install on xcode generator, so skip install output checks
        for output in expected_install_outputs:
            assert install_prefix is not None
            if isinstance(output, list):
                output, content = output[0], output[1]
            else:
                content = None
            output = _substitute_variables(output)
            output_path = Path(install_prefix.name) / output
            if not output_path.exists():
                pytest.fail(f"Expected install output not found: {output}")
            if content is not None:
                actual_content = output_path.read_text()
                if content not in actual_content:
                    pytest.fail(
                        f"Expected '{content}' in installed {output}, got:\n{actual_content}"
                    )

    if install_prefix is not None:
        install_prefix.cleanup()

    # Run verification commands (auto-adapts for Windows if no override)
    verify_config = config.get("verify", {})
    # Check if there's a platform-specific commands override
    current_platform = platform.system().lower()
    has_platform_override = f"commands_{current_platform}" in verify_config
    verify_commands = get_platform_value(verify_config, "commands", [])

    # A require_qt example's programs need Qt's DLLs on PATH on Windows.
    if IS_WINDOWS and config.get("skip", {}).get("require_qt"):
        verify_env = qt_runtime_env()
    else:
        verify_env = dict(os.environ)
    # The uv commands an example runs use the Python running these tests, as
    # CI's UV_PYTHON has them do. Left to choose, each takes the newest one
    # installed, and a wheel `uv build` made for one won't install into the
    # venv `uv sync` made with another.
    verify_env.setdefault("UV_PYTHON", sys.executable)

    for cmd_config in verify_commands:
        run_cmd = cmd_config.get("run")
        if not run_cmd:
            continue

        # Expand ${...} platform placeholders before any command adaptation
        # or path resolution.
        run_cmd = _substitute_variables(run_cmd)

        # Adapt command for Windows if no platform-specific override exists
        if IS_WINDOWS and not has_platform_override:
            run_cmd = adapt_command_for_windows(run_cmd)

        # Adapt ninja commands to make when using make generator
        if generator == "make" and run_cmd.startswith("ninja "):
            run_cmd = "make " + run_cmd[6:]  # Replace "ninja " with "make "

        # Adapt executable paths for xcode generator
        # Map ./build/<exe> to ./build/Release/<exe>
        # xcodebuild puts outputs in build/Release/ when the xcodeproj
        # is in build/ and xcodebuild runs from the project root
        if generator == "xcode":
            import re

            # Match ./build/<name> or build/<name> where <name> has no extension
            match = re.match(r"^(\./)?build/([^/\s]+)(\s.*)?$", run_cmd)
            if match:
                prefix = match.group(1) or ""
                exe_name = match.group(2)
                args = match.group(3) or ""
                # Only adapt if no extension (likely an executable)
                if "." not in exe_name:
                    run_cmd = f"{prefix}build/Release/{exe_name}{args}"

            # Handle build/<subdir>/<name> patterns (like build/debug/variant_demo)
            match = re.match(r"^(\./)?build/([^/]+)/([^/\s]+)(\s.*)?$", run_cmd)
            if match:
                prefix = match.group(1) or ""
                subdir = match.group(2)
                exe_name = match.group(3)
                args = match.group(4) or ""
                # Only adapt if it's not an obj directory and no extension
                if not subdir.startswith("obj") and "." not in exe_name:
                    run_cmd = f"{prefix}build/Release/{exe_name}{args}"

        # Resolve command path relative to work_dir
        cmd_path = work_dir / run_cmd.split()[0]  # Check first word as path
        if cmd_path.exists():
            run_cmd = str(cmd_path) + run_cmd[len(run_cmd.split()[0]) :]

        # 30s suits a command that just runs what was built. One that reaches
        # the network needs to say so -- see 50_pyproject.
        result = subprocess.run(
            run_cmd,
            shell=True,
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=cmd_config.get("timeout", 30),
            env=verify_env,
        )

        # Check expected return code
        expected_code = cmd_config.get("expect_returncode", 0)
        if result.returncode != expected_code:
            print(f"Command stdout:\n{result.stdout}")
            print(f"Command stderr:\n{result.stderr}")
            pytest.fail(
                f"Command '{run_cmd}' returned {result.returncode}, "
                f"expected {expected_code}"
            )

        # Check expected stdout
        expect_stdout = cmd_config.get("expect_stdout")
        if expect_stdout is not None:
            if expect_stdout not in result.stdout:
                pytest.fail(
                    f"Expected '{expect_stdout}' in stdout, got:\n{result.stdout}"
                )

        # Check expected file content
        expect_file = cmd_config.get("expect_file")
        expect_content = cmd_config.get("expect_content")
        if expect_file and expect_content:
            file_path = work_dir / expect_file
            if not file_path.exists():
                pytest.fail(f"Expected file not found: {expect_file}")
            actual_content = file_path.read_text()
            if expect_content not in actual_content:
                pytest.fail(
                    f"Expected '{expect_content}' in {expect_file}, "
                    f"got:\n{actual_content}"
                )

    if test_config.get("configure_twice") and generator == "ninja":
        _check_configure_twice(
            work_dir,
            build_dir,
            generator,
            test_config,
            variants,
            tc_vars,
            variant_build_dirs,
        )

    # Run rebuild tests with the generators that build incrementally
    rebuild_tests = config.get("rebuild", [])
    if rebuild_tests and generator in ("ninja", "make"):
        skip_config = config.get("skip", {})
        # Check if rebuild tests should be skipped on Windows
        if sys.platform == "win32" and skip_config.get("rebuild_on_windows"):
            pass  # Skip rebuild tests on Windows
        else:
            # Make sure ninja is available for rebuild tests
            if generator == "ninja" and _find_ninja() is None:
                pytest.skip("ninja not available for rebuild tests")

            for rebuild_config in rebuild_tests:
                if generator not in rebuild_config.get("generators", ["ninja"]):
                    continue
                run_rebuild_test(
                    work_dir,
                    build_dir,
                    rebuild_config,
                    toolchain=toolchain,
                    generator=generator,
                )


# Discover examples and create test parameters
EXAMPLES = discover_examples()


def build_example_params() -> list[pytest.ParameterSet]:
    """Build a complete pytest parameter matrix, including toolchains."""
    params: list[pytest.ParameterSet] = []

    for example_dir in EXAMPLES:
        config = load_test_config(example_dir)
        requested_toolchains = get_requested_toolchains(config)

        # Examples that drive `conan install` share a global Conan cache. Keep
        # them on a single xdist worker (see --dist loadgroup) so parallel
        # workers don't race to register the same recipe, which fails with
        # "Reference ... already exists".
        marks = (
            (pytest.mark.xdist_group("conan"),)
            if (example_dir / "conanfile.txt").exists()
            else ()
        )

        for generator in GENERATORS:
            for toolchain in requested_toolchains:
                test_id = f"{example_dir.name}-{generator}"
                if toolchain:
                    test_id = f"{test_id}-{toolchain}"
                params.append(
                    pytest.param(
                        example_dir,
                        generator,
                        toolchain,
                        id=test_id,
                        marks=marks,
                    )
                )

    return params


EXAMPLE_PARAMS = build_example_params()


@pytest.mark.parametrize(
    ("example_dir", "generator", "toolchain"),
    EXAMPLE_PARAMS,
)
def test_example(
    example_dir: Path,
    tmp_path: Path,
    generator: str,
    toolchain: str | None,
) -> None:
    """Run an example project end-to-end.

    Tests combinations of:
    - Generators: ninja (build.ninja), make (Makefile), xcode
    - Toolchains: from each example's test configuration
    """
    run_example(example_dir, tmp_path, generator, toolchain)


@pytest.mark.parametrize("example_dir", EXAMPLES, ids=lambda p: p.name)
def test_example_nested(example_dir: Path, tmp_path: Path) -> None:
    """Build the example as a subdirectory of another project.

    ``add_subdirectory`` puts a script somewhere every path frame differs:
    its ``root_dir`` is its own directory, its outputs land under
    ``build/<subdir>/``, and the build tool runs in the parent's build
    directory. Code that mixes those frames still passes when the example
    is the top-level project, where they coincide. Nested, it builds in the
    wrong place or never converges, so the outputs must turn up where they
    should and a second build must find nothing to do.

    An example that can't be nested says why under ``[skip] nested``.
    """
    config = load_test_config(example_dir)
    test_config = config.get("test", {})
    skip_config = config.get("skip", {})
    reason = should_skip(config) or skip_config.get("nested")
    if reason:
        pytest.skip(reason)
    if "ninja" in [g.lower() for g in skip_config.get("generators", [])]:
        pytest.skip("Skipped for ninja generator")
    if test_config.get("variants") or test_config.get("build_command"):
        pytest.skip("variants and custom build commands run only top-level")
    ninja_cmd = _find_ninja()
    if ninja_cmd is None:
        pytest.skip("ninja not available")

    outer = tmp_path / "outer"
    shutil.copytree(
        example_dir,
        outer / example_dir.name,
        ignore=shutil.ignore_patterns(
            "build", "compile_commands.json", ".venv", "dist", "__pycache__"
        ),
    )
    (outer / "pcons-build.py").write_text(
        "from pcons import Project, add_subdirectory\n"
        "project = Project('outer')\n"
        f"add_subdirectory({example_dir.name!r})\n",
        encoding="utf-8",
    )
    build_dir = outer / "build"
    # The first requested toolchain this host has, as the top-level run uses.
    current_platform = platform.system().lower()
    toolchain = next(
        (
            tc
            for tc in get_requested_toolchains(config)
            if tc is None or _toolchain_is_available(tc, current_platform)
        ),
        None,
    )
    _run_generate(
        outer,
        build_dir,
        "ninja",
        test_config,
        variables={"TOOLCHAIN": toolchain} if toolchain else None,
    )

    def ninja(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*ninja_cmd, "-C", str(build_dir), *args],
            cwd=outer,
            capture_output=True,
            text=True,
            timeout=test_config.get("build_timeout", 120),
        )

    result = ninja(*get_platform_value(test_config, "build_targets", []))
    if result.returncode != 0:
        print(f"Ninja stdout:\n{result.stdout}\nNinja stderr:\n{result.stderr}")
        pytest.fail(f"ninja failed nested, with code {result.returncode}")

    # Nested, a product sits below a directory named for the example:
    # build/<ex>/app, build/<prefix>/<ex>/lib, obj.app/<ex>/src/... Whole-build
    # files (build.ninja) stay at the top. So a file matches an expected path
    # once the example's name is dropped from its own.
    name = example_dir.name
    built = {
        Path(*(part for part in f.relative_to(outer).parts if part != name)).as_posix()
        for f in build_dir.rglob("*")
    }
    expected_outputs = adapt_outputs_for_generator(
        get_platform_value(
            test_config,
            "expected_outputs",
            [],
            adapt_for_windows=True,
            gcc_toolchain=toolchain == "gcc",
        ),
        "ninja",
        "",
    )
    for output in expected_outputs:
        output = Path(_substitute_variables(output)).as_posix()
        if output.startswith("build/") and not fnmatch.filter(built, output):
            pytest.fail(f"Expected output not found nested: {output}")

    result = ninja("-n")
    if "no work to do" not in result.stdout:
        pytest.fail(f"A nested build left work to do:\n{result.stdout}")


# If no examples found, create a placeholder test
if not EXAMPLE_PARAMS:

    def test_no_examples() -> None:
        """Placeholder when no examples are found."""
        pytest.skip("No example projects found in examples/")


def _invoke_explain(
    example_dir: Path, build_dir: Path, toolchain: str | None = None
) -> Any:
    """Run `pcons explain` in-process, restoring the global state it touches.

    -C chdirs the process and the commands rebind the root logger's
    handlers; both must be undone or they leak into every later test.
    """
    import logging

    from click.testing import CliRunner

    from pcons.cli import cli

    argv = [
        "-C",
        str(example_dir),
        "-B",
        str(build_dir),
        "explain",
        "--color",
        "never",
    ]
    if toolchain:
        argv.append(f"TOOLCHAIN={toolchain}")

    cwd = os.getcwd()
    handlers = logging.root.handlers[:]
    level = logging.root.level
    try:
        return CliRunner().invoke(cli, argv, catch_exceptions=False)
    finally:
        os.chdir(cwd)
        logging.root.handlers[:] = handlers
        logging.root.setLevel(level)


@pytest.mark.parametrize("example_dir", discover_examples(), ids=lambda p: p.name)
def test_example_explain(
    example_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`pcons explain` runs clean on every runnable example.

    In-process, unlike the end-to-end runs above, so the explain rendering
    paths are exercised (and coverage-measured) across the whole example
    corpus. Explain writes no build files, so the whole pass costs seconds.
    """
    config = load_test_config(example_dir)
    reason = should_skip(config)
    if reason:
        pytest.skip(reason)
    # In-process, so the tool choices pytest was started with (FC=flang
    # pytest ...) are handed back, as the end-to-end runs hand them to pcons.
    for var, value in USER_TOOL_ENV.items():
        monkeypatch.setenv(var, value)

    # Honor the example's toolchain request (e.g. the C++ modules examples
    # need msvc on Windows; default detection would pick clang-cl), the way
    # the end-to-end runs do — but one toolchain suffices for this pass.
    toolchain = None
    requested = get_requested_toolchains(config)
    if requested != [None]:
        current_platform = platform.system().lower()
        available = [
            t for t in requested if t and _toolchain_is_available(t, current_platform)
        ]
        if not available:
            pytest.skip(f"No requested toolchain available: {requested}")
        toolchain = available[0]

    result = _invoke_explain(example_dir, tmp_path / "build", toolchain)
    assert result.exit_code == 0, result.output
    assert "## Explanation of Targets and Environments" in result.output
