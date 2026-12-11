# SPDX-License-Identifier: MIT
"""Tests for semantic presets (warnings, sanitize, profile, lto, hardened).

Each toolchain family defines its own flags for each preset.
"""

from __future__ import annotations

import pytest

from pcons.configure.platform import get_platform
from pcons.core.environment import Environment
from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain
from pcons.toolchains.gcc import GccToolchain
from pcons.toolchains.llvm import LlvmToolchain
from pcons.toolchains.presets import (
    CrossPreset,
    linux_cross,
    target_platform_for_triple,
)
from tests.support import apply_feature, apply_variant


def _concrete_msvc() -> MsvcCompatibleToolchain:
    class ConcreteMsvc(MsvcCompatibleToolchain):
        pass

    return ConcreteMsvc("test-msvc")


def _make_unix_env() -> Environment:
    """Create an environment with cc, cxx, and link tools."""
    env = Environment()
    cc = env.add_tool("cc")
    cc.set("cmd", "gcc")
    cc.set("flags", [])
    cc.set("defines", [])

    cxx = env.add_tool("cxx")
    cxx.set("cmd", "g++")
    cxx.set("flags", [])
    cxx.set("defines", [])

    link = env.add_tool("link")
    link.set("cmd", "gcc")
    link.set("flags", [])
    return env


def _make_msvc_env() -> Environment:
    """Create an environment with MSVC-style tools."""
    env = Environment()
    cc = env.add_tool("cc")
    cc.set("cmd", "cl.exe")
    cc.set("flags", [])
    cc.set("defines", [])

    cxx = env.add_tool("cxx")
    cxx.set("cmd", "cl.exe")
    cxx.set("flags", [])
    cxx.set("defines", [])

    link = env.add_tool("link")
    link.set("cmd", "link.exe")
    link.set("flags", [])
    return env


class TestUnixPresets:
    """Tests for Unix (GCC/LLVM) preset application."""

    def test_warnings_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        toolchain = GccToolchain()
        apply_feature(toolchain, env, "warnings")

        assert "-Wall" in env.cc.flags
        assert "-Wextra" in env.cc.flags
        assert "-Wpedantic" in env.cc.flags
        assert "-Wall" in env.cxx.flags
        # warnings no longer forces -Werror; that's the separate `werror` preset.
        assert "-Werror" not in env.cc.flags

    def test_werror_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        toolchain = GccToolchain()
        apply_feature(toolchain, env, "werror")

        assert "-Werror" in env.cc.flags
        assert "-Werror" in env.cxx.flags
        # orthogonal: werror adds only -Werror, not the warning set
        assert "-Wall" not in env.cc.flags

    def test_sanitize_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        toolchain = LlvmToolchain()
        apply_feature(toolchain, env, "sanitize")

        assert "-fsanitize=address,undefined" in env.cc.flags
        assert "-fno-omit-frame-pointer" in env.cc.flags
        assert "-fsanitize=address,undefined" in env.cxx.flags
        # Link flags too
        assert "-fsanitize=address,undefined" in env.link.flags

    def test_profile_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        toolchain = GccToolchain()
        apply_feature(toolchain, env, "profile")

        assert "-pg" in env.cc.flags
        assert "-g" in env.cc.flags
        assert "-pg" in env.link.flags

    def test_lto_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        toolchain = GccToolchain()
        apply_feature(toolchain, env, "lto")

        assert "-flto" in env.cc.flags
        assert "-flto" in env.cxx.flags
        assert "-flto" in env.link.flags

    @pytest.mark.parametrize(
        ("triple", "link_flags"),
        [
            ("x86_64-linux-gnu", ("-pie", "-Wl,-z,relro,-z,now")),
            ("aarch64-apple-darwin", None),
            ("x86_64-w64-mingw32", ("-Wl,--dynamicbase,--nxcompat",)),
        ],
    )
    def test_hardened_preset(self, triple, link_flags):
        """-fPIE, -pie and RELRO are ELF's: ld64 and MinGW's ld reject -z."""
        target = target_platform_for_triple(triple)
        preset = GccToolchain().make_feature_preset("hardened", target)
        assert preset is not None
        flags = {c.tool: c.flags for c in preset.contributions}
        elf = link_flags is not None and "-pie" in link_flags
        assert flags["cc"] == (
            "-fstack-protector-strong",
            "-D_FORTIFY_SOURCE=2",
            *(("-fPIE",) if elf else ()),
        )
        assert flags.get("link") == link_flags

    def test_hardened_preset_for_the_msvc_abi(self, monkeypatch):
        """clang for the MSVC ABI rejects -fPIE; Control Flow Guard stands
        in for RELRO, as in MSVC's preset."""
        monkeypatch.setattr(LlvmToolchain, "abi", property(lambda _: "msvc"))
        target = target_platform_for_triple("x86_64-pc-windows-msvc")
        preset = LlvmToolchain().make_feature_preset("hardened", target)
        assert preset is not None
        flags = {c.tool: c.flags for c in preset.contributions}
        assert flags["cxx"] == ("-fstack-protector-strong", "-Xclang", "-cfguard")
        assert flags["link"] == ("-Wl,/guard:cf",)

    def test_hardened_follows_the_cross_target(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = LlvmToolchain()
        env.apply_cross_preset(linux_cross("aarch64-linux-gnu"))
        env.apply_preset("hardened")

        assert "-Wl,-z,relro,-z,now" in env.link.flags

    def test_a_cross_target_after_hardened_raises(self, test_project):  # noqa: F811
        """Its flags were chosen for the build machine."""
        env = _make_unix_env()
        env._toolchain = LlvmToolchain()
        env.apply_preset("hardened")
        triple = "x86_64-w64-mingw32" if get_platform().is_linux else "x86_64-linux-gnu"

        with pytest.raises(ValueError, match="before preset 'hardened'"):
            env.apply_cross_preset(
                CrossPreset(name="other", arch="x86_64", triple=triple)
            )

    def test_pthread_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        apply_feature(GccToolchain(), env, "pthread")

        assert "-pthread" in env.cc.flags
        assert "-pthread" in env.cxx.flags
        assert "-pthread" in env.link.flags

    def test_coverage_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        apply_feature(LlvmToolchain(), env, "coverage")

        assert "--coverage" in env.cc.flags
        assert "--coverage" in env.link.flags

    def test_fast_math_preset(self, test_project):  # noqa: F811
        env = _make_unix_env()
        apply_feature(GccToolchain(), env, "fast-math")

        assert "-ffast-math" in env.cc.flags
        assert "-ffast-math" in env.link.flags

    def test_unknown_preset_has_no_realization(self):
        assert GccToolchain().make_feature_preset("nonexistent") is None

    def test_multiple_presets_combine(self, test_project):  # noqa: F811
        """Applying multiple presets should combine flags."""
        env = _make_unix_env()
        toolchain = GccToolchain()
        apply_feature(toolchain, env, "warnings")
        apply_feature(toolchain, env, "sanitize")

        assert "-Wall" in env.cc.flags
        assert "-fsanitize=address,undefined" in env.cc.flags

    def test_preset_without_link_tool(self, test_project):  # noqa: F811
        """Presets should work even without a link tool."""
        env = Environment()
        cc = env.add_tool("cc")
        cc.set("flags", [])
        cc.set("defines", [])

        toolchain = GccToolchain()
        apply_feature(toolchain, env, "sanitize")

        assert "-fsanitize=address,undefined" in env.cc.flags

    def test_preset_via_env_apply_preset(self, test_project):  # noqa: F811
        """Test the Environment.apply_preset() delegate method."""
        env = _make_unix_env()
        env._toolchain = GccToolchain()

        env.apply_preset("warnings")

        assert "-Wall" in env.cc.flags
        assert "-Wextra" in env.cc.flags


class TestMsvcPresets:
    """Tests for MSVC-compatible preset application."""

    def test_warnings_preset(self, test_project):  # noqa: F811
        from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain

        env = _make_msvc_env()

        # MsvcCompatibleToolchain is abstract, so use a concrete subclass
        # or just call apply_preset directly on an instance
        class ConcreteMsvc(MsvcCompatibleToolchain):
            pass

        toolchain = ConcreteMsvc("test-msvc")
        apply_feature(toolchain, env, "warnings")

        assert "/W4" in env.cc.flags
        assert "/W4" in env.cxx.flags
        # /WX (warnings-as-errors) is the separate `werror` preset now.
        assert "/WX" not in env.cc.flags

    def test_werror_preset(self, test_project):  # noqa: F811
        env = _make_msvc_env()
        toolchain = _concrete_msvc()
        apply_feature(toolchain, env, "werror")

        assert "/WX" in env.cc.flags
        assert "/WX" in env.cxx.flags
        assert "/W4" not in env.cc.flags

    def test_sanitize_preset(self, test_project):  # noqa: F811
        from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain

        env = _make_msvc_env()

        class ConcreteMsvc(MsvcCompatibleToolchain):
            pass

        toolchain = ConcreteMsvc("test-msvc")
        apply_feature(toolchain, env, "sanitize")

        assert "/fsanitize=address" in env.cc.flags

    def test_lto_preset(self, test_project):  # noqa: F811
        from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain

        env = _make_msvc_env()

        class ConcreteMsvc(MsvcCompatibleToolchain):
            pass

        toolchain = ConcreteMsvc("test-msvc")
        apply_feature(toolchain, env, "lto")

        assert "/GL" in env.cc.flags
        assert "/LTCG" in env.link.flags

    def test_hardened_preset(self, test_project):  # noqa: F811
        from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain

        env = _make_msvc_env()

        class ConcreteMsvc(MsvcCompatibleToolchain):
            pass

        toolchain = ConcreteMsvc("test-msvc")
        apply_feature(toolchain, env, "hardened")

        assert "/GS" in env.cc.flags
        assert "/guard:cf" in env.cc.flags
        assert "/DYNAMICBASE" in env.link.flags
        assert "/NXCOMPAT" in env.link.flags

    def test_profile_preset(self, test_project):  # noqa: F811
        from pcons.toolchains._msvc_compat import MsvcCompatibleToolchain

        env = _make_msvc_env()

        class ConcreteMsvc(MsvcCompatibleToolchain):
            pass

        toolchain = ConcreteMsvc("test-msvc")
        apply_feature(toolchain, env, "profile")

        # MSVC profile is linker-only
        assert "/PROFILE" in env.link.flags

    def test_openmp_preset(self, test_project):  # noqa: F811
        env = _make_msvc_env()
        toolchain = _concrete_msvc()
        apply_feature(toolchain, env, "openmp")

        assert "/openmp" in env.cc.flags
        assert "/openmp" in env.cxx.flags
        # The OpenMP runtime arrives via /DEFAULTLIB directives in the objects.
        assert env.link.flags == []

    def test_fast_math_preset(self, test_project):  # noqa: F811
        env = _make_msvc_env()
        toolchain = _concrete_msvc()
        apply_feature(toolchain, env, "fast-math")

        assert "/fp:fast" in env.cc.flags

    def test_unknown_preset_has_no_realization(self):
        assert _concrete_msvc().make_feature_preset("nonexistent") is None


class TestCxxStandard:
    """Tests for the env.cxx.set_standard() tool-namespace setting across toolchains."""

    def test_gcc_sets_std_on_cxx_only(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.cxx.set_standard("c++20")
        assert "-std=c++20" in env.cxx.flags
        assert "-std=c++20" not in env.cc.flags  # C++ standard, not C

    def test_msvc_concrete_standard(self, test_project):  # noqa: F811
        env = _make_msvc_env()
        env._toolchain = _concrete_msvc()
        env.cxx.set_standard(20)
        assert "/std:c++20" in env.cxx.flags

    def test_msvc_maps_above_20_to_latest(self, test_project):  # noqa: F811
        # MSVC has no /std:c++23 switch, so c++23/c++26 -> /std:c++latest.
        env = _make_msvc_env()
        env._toolchain = _concrete_msvc()
        env.cxx.set_standard("c++23")
        assert "/std:c++latest" in env.cxx.flags

    def test_applies_once_across_toolchains(self, test_project):  # noqa: F811
        # Toolchains sharing the cxx tool (swift + llvm in C++-interop envs)
        # realize identical standard presets; the fan-out dedup must apply
        # just one, not double -std=c++20.
        from pcons.toolchains.llvm import LlvmToolchain

        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env._additional_toolchains = [LlvmToolchain()]
        env.cxx.set_standard("c++20")
        assert env.cxx.flags.count("-std=c++20") == 1

    def test_cloned_env_standard_replaces(self, tmp_path, gcc_toolchain):
        from pcons import Project

        project = Project("std", root_dir=tmp_path, build_dir="build")
        base = project.Environment(toolchain=gcc_toolchain)
        base.cxx.set_standard("c++17")
        env = base.clone()
        env.cxx.set_standard("c++20")
        assert [f for f in env.cxx.flags if f.startswith("-std=")] == ["-std=c++20"]
        assert [f for f in base.cxx.flags if f.startswith("-std=")] == ["-std=c++17"]

    def test_msvc_style_standard_replaces(self, tmp_path, clang_cl_toolchain):
        from pcons import Project

        project = Project("std", root_dir=tmp_path, build_dir="build")
        env = project.Environment(toolchain=clang_cl_toolchain)
        env.cxx.set_standard("c++17")
        env.cxx.set_standard("c++20")
        assert [f for f in env.cxx.flags if f.startswith("/std:")] == ["/std:c++20"]

    def test_accepts_int_str_and_prefixed(self, test_project):  # noqa: F811
        for value in (20, "20", "c++20"):
            env = _make_unix_env()
            env._toolchain = GccToolchain()
            env.cxx.set_standard(value)
            assert "-std=c++20" in env.cxx.flags

    def test_invalid_standard_raises(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        with pytest.raises(ValueError, match="Unsupported C\\+\\+ standard"):
            env.cxx.set_standard("c++19")
        with pytest.raises(ValueError, match="Invalid C\\+\\+ standard"):
            env.cxx.set_standard("bogus")

    def test_explain_attributes_to_language(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.cxx.set_standard("c++20")
        rows = [r for r in env.cxx.explain().rows if r.token == "-std=c++20"]
        assert rows and rows[0].source == "c++20" and rows[0].category == "language"


def _make_fortran_env() -> Environment:
    """Environment with a Fortran compiler tool (fc) and a linker."""
    env = Environment()
    fc = env.add_tool("fc")
    fc.set("cmd", "gfortran")
    fc.set("flags", [])
    fc.set("defines", [])
    link = env.add_tool("link")
    link.set("cmd", "gfortran")
    link.set("flags", [])
    return env


class TestFortranPresets:
    """Feature presets realize on the Fortran compiler (fc), not cc/cxx."""

    def test_warnings_targets_fc(self, test_project):  # noqa: F811
        from pcons.toolchains.gfortran import GfortranToolchain

        env = _make_fortran_env()
        apply_feature(GfortranToolchain(), env, "warnings")

        assert "-Wall" in env.fc.flags
        assert "-Wextra" in env.fc.flags
        assert "-Werror" not in env.fc.flags

    def test_werror_targets_fc(self, test_project):  # noqa: F811
        from pcons.toolchains.gfortran import GfortranToolchain

        env = _make_fortran_env()
        apply_feature(GfortranToolchain(), env, "werror")

        assert "-Werror" in env.fc.flags


class TestWasmPresets:
    """WASM toolchains are clang-based and inherit the C/C++ realizations."""

    def test_emscripten_inherits_warnings(self, test_project):  # noqa: F811
        from pcons.toolchains.emscripten import EmscriptenToolchain

        env = _make_unix_env()
        apply_feature(EmscriptenToolchain(), env, "warnings")

        assert "-Wall" in env.cc.flags
        assert "-Werror" not in env.cc.flags

    def test_emscripten_werror(self, test_project):  # noqa: F811
        from pcons.toolchains.emscripten import EmscriptenToolchain

        env = _make_unix_env()
        apply_feature(EmscriptenToolchain(), env, "werror")

        assert "-Werror" in env.cc.flags


@pytest.fixture
def clean_registry():
    """Isolate the contributed-preset registry for a test."""
    from pcons.core import preset as preset_mod

    saved = dict(preset_mod._PRESET_REGISTRY)
    preset_mod._PRESET_REGISTRY.clear()
    try:
        yield
    finally:
        preset_mod._PRESET_REGISTRY.clear()
        preset_mod._PRESET_REGISTRY.update(saved)


class TestPresetRegistry:
    """Contributed feature presets via register_preset / @preset (see docs/presets.md)."""

    def test_register_and_apply(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import ToolContribution as TC
        from pcons.core.preset import register_preset

        register_preset(
            "acme/strict",
            lambda tc: [TC("cc", flags=("-Wshadow",)), TC("cxx", flags=("-Wshadow",))],
        )
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.apply_preset("acme/strict")
        assert "-Wshadow" in env.cc.flags
        rows = [r for r in env.cc.explain().rows if r.token == "-Wshadow"]
        assert rows and rows[0].source == "acme/strict"

    def test_decorator_form(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import ToolContribution as TC
        from pcons.core.preset import preset as preset_deco

        @preset_deco("acme/x")
        def _x(tc):
            return [TC("cc", flags=("-Dfoo",))]

        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.apply_preset("acme/x")
        assert "-Dfoo" in env.cc.flags

    def test_builtin_wins_over_registry(self, test_project, clean_registry):  # noqa: F811
        # A registry entry shadowing a built-in name is ignored (toolchain-first).
        from pcons.core.preset import ToolContribution as TC
        from pcons.core.preset import register_preset

        register_preset("warnings", lambda tc: [TC("cc", flags=("-WREGISTRY",))])
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.apply_preset("warnings")
        assert "-Wall" in env.cc.flags
        assert "-WREGISTRY" not in env.cc.flags

    def test_resolver_none_is_silent_noop(self, test_project, clean_registry, caplog):  # noqa: F811
        # Registered but not applicable to this toolchain -> no flags, no warning.
        from pcons.core.preset import register_preset

        register_preset("acme/na", lambda tc: None)
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        with caplog.at_level("WARNING"):
            env.apply_preset("acme/na")
        assert env.cc.flags == []
        assert "Unknown preset" not in caplog.text

    def test_truly_unknown_raises(self, test_project, clean_registry):  # noqa: F811
        """A typo'd preset name must not produce a quietly less-configured
        build (docs/presets.md, "Preset application")."""
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        with pytest.raises(ValueError, match="Unknown preset"):
            env.apply_preset("nope/never-registered")

    def test_bare_name_warns(self, test_project, clean_registry, caplog):  # noqa: F811
        from pcons.core.preset import register_preset

        with caplog.at_level("WARNING"):
            register_preset("bare", lambda tc: None)
        assert "without a scope" in caplog.text

    def test_list_presets_sorted_with_scope(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import list_presets, register_preset

        register_preset("z/b", lambda tc: None)
        register_preset("a/a", lambda tc: None, description="first")
        entries = list_presets()
        assert [e.name for e in entries] == ["a/a", "z/b"]
        assert entries[0].scope == "a" and entries[0].description == "first"


class TestImperativePreset:
    """The imperative escape hatch: register_preset(..., imperative=True)."""

    def test_imperative_mutates_and_is_noted(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import register_preset

        def to_o3(env):
            if "-O2" in env.cxx.flags:
                env.cxx.flags.remove("-O2")  # the realistic case: remove a flag
            env.cxx.flags.append("-O3")

        register_preset("acme/o3", to_o3, imperative=True, description="O2->O3")
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.cxx.flags.append("-O2")
        env.apply_preset("acme/o3")

        assert "-O2" not in env.cxx.flags
        assert "-O3" in env.cxx.flags
        exp = env.cxx.explain()
        assert ("acme/o3", "O2->O3") in exp.imperative
        assert "acme/o3 - O2->O3" in str(exp)

    def test_imperative_survives_clone(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import register_preset

        register_preset(
            "acme/x",
            lambda env: env.cxx.flags.append("-DX"),
            imperative=True,
            description="adds -DX",
        )
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        env.apply_preset("acme/x")
        clone = env.clone()
        assert ("acme/x", "adds -DX") in clone.explain().imperative

    def test_imperative_not_resolved_as_declarative(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import register_preset, resolve_registered_feature

        register_preset("acme/y", lambda env: None, imperative=True)
        assert resolve_registered_feature("acme/y", GccToolchain()) is None


class TestOpenmpPreset:
    """openmp is realized dynamically (Apple clang needs external libomp)."""

    def test_non_apple_compiler_uses_fopenmp(self, test_project, monkeypatch):  # noqa: F811
        env = _make_unix_env()
        toolchain = GccToolchain()
        monkeypatch.setattr(
            GccToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": False
        )
        apply_feature(toolchain, env, "openmp")

        assert "-fopenmp" in env.cc.flags
        assert "-fopenmp" in env.cxx.flags
        assert "-fopenmp" in env.link.flags

    def test_apple_clang_uses_homebrew_libomp(
        self, test_project, monkeypatch, tmp_path
    ):  # noqa: F811
        libomp = tmp_path / "libomp"
        (libomp / "include").mkdir(parents=True)
        (libomp / "include" / "omp.h").write_text("")
        monkeypatch.setattr(
            LlvmToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": True
        )
        monkeypatch.setattr(LlvmToolchain, "LIBOMP_PREFIXES", (str(libomp),))

        env = _make_unix_env()
        apply_feature(LlvmToolchain(), env, "openmp")

        assert "-Xclang" in env.cxx.flags
        assert "-fopenmp" in env.cxx.flags
        assert f"-I{libomp}/include" in env.cxx.flags
        assert f"-L{libomp}/lib" in env.link.flags
        assert "-lomp" in env.link.flags

    def test_each_tool_gets_its_own_compilers_flags(
        self, test_project, monkeypatch, tmp_path
    ):  # noqa: F811
        """$CC naming Homebrew's clang while C++ stays Apple's: the C
        compiler takes -fopenmp, and the C++ compiler and the link (which
        the C++ driver runs for a program with C++ in it) Apple clang's
        flags."""
        libomp = tmp_path / "libomp"
        (libomp / "include").mkdir(parents=True)
        (libomp / "include" / "omp.h").write_text("")
        monkeypatch.setattr(LlvmToolchain, "LIBOMP_PREFIXES", (str(libomp),))
        monkeypatch.setattr(
            LlvmToolchain,
            "_compiler_is_apple_clang",
            lambda _, tool="cxx": tool == "cxx",
        )

        toolchain = LlvmToolchain()
        toolchain._tools = {name: object() for name in ("cc", "cxx", "link")}
        preset = toolchain.make_feature_preset("openmp")

        assert preset is not None
        flags = {c.tool: c.flags for c in preset.contributions}
        assert flags["cc"] == ("-fopenmp",)
        assert flags["cxx"][:2] == ("-Xclang", "-fopenmp")
        assert "-lomp" in flags["link"]

    def test_apple_clang_without_libomp_is_unavailable(self, test_project, monkeypatch):  # noqa: F811
        monkeypatch.setattr(
            LlvmToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": True
        )
        monkeypatch.setattr(LlvmToolchain, "LIBOMP_PREFIXES", ())

        assert LlvmToolchain().make_feature_preset("openmp") is None

    def test_unavailable_openmp_raises_clear_error(self, test_project, monkeypatch):  # noqa: F811
        monkeypatch.setattr(
            LlvmToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": True
        )
        monkeypatch.setattr(LlvmToolchain, "LIBOMP_PREFIXES", ())

        env = _make_unix_env()
        env._toolchain = LlvmToolchain()
        with pytest.raises(ValueError, match="not available.*has_preset"):
            env.apply_preset("openmp")

    def test_gfortran_openmp(self, test_project):  # noqa: F811
        from pcons.toolchains.gfortran import GfortranToolchain

        env = _make_fortran_env()
        apply_feature(GfortranToolchain(), env, "openmp")

        assert "-fopenmp" in env.fc.flags
        assert "-fopenmp" in env.link.flags

    def test_wasm_toolchains_lack_openmp(self, test_project):  # noqa: F811
        from pcons.toolchains.emscripten import EmscriptenToolchain
        from pcons.toolchains.wasi import WasiToolchain

        assert EmscriptenToolchain().make_feature_preset("openmp") is None
        assert WasiToolchain().make_feature_preset("openmp") is None
        # But they keep the other clang-flag presets.
        assert EmscriptenToolchain().make_feature_preset("pthread") is not None


class TestHasPreset:
    """env.has_preset(): the declarative guard for optional features."""

    def test_static_preset_available(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        assert env.has_preset("pthread")
        assert env.has_preset("fast-math")

    def test_unknown_name_is_false_not_error(self, test_project):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        assert not env.has_preset("nonexistent")

    def test_msvc_lacks_pthread_and_coverage(self, test_project):  # noqa: F811
        env = _make_msvc_env()
        env._toolchain = _concrete_msvc()
        assert not env.has_preset("pthread")
        assert not env.has_preset("coverage")
        assert env.has_preset("openmp")
        assert env.has_preset("fast-math")

    def test_openmp_mirrors_availability(self, test_project, monkeypatch):  # noqa: F811
        env = _make_unix_env()
        env._toolchain = LlvmToolchain()
        monkeypatch.setattr(
            LlvmToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": True
        )
        monkeypatch.setattr(LlvmToolchain, "LIBOMP_PREFIXES", ())
        assert not env.has_preset("openmp")
        monkeypatch.setattr(
            LlvmToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": False
        )
        assert env.has_preset("openmp")

    def test_contributed_preset(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import ToolContribution as TC
        from pcons.core.preset import register_preset

        register_preset("acme/strict", lambda tc: [TC("cc", flags=("-Wshadow",))])
        register_preset("acme/na", lambda tc: None)
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        assert env.has_preset("acme/strict")
        assert not env.has_preset("acme/na")  # resolves to None here

    def test_imperative_preset(self, test_project, clean_registry):  # noqa: F811
        from pcons.core.preset import register_preset

        register_preset("acme/o3", lambda env: None, imperative=True, description="x")
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        assert env.has_preset("acme/o3")

    def test_guard_then_apply_idiom(self, test_project, monkeypatch):  # noqa: F811
        monkeypatch.setattr(
            GccToolchain, "_compiler_is_apple_clang", lambda _, tool="cxx": False
        )
        env = _make_unix_env()
        env._toolchain = GccToolchain()
        if env.has_preset("openmp"):
            env.apply_preset("openmp")
        assert "-fopenmp" in env.cxx.flags


class TestFortranVariants:
    """Variants realize on fc for Fortran toolchains.

    Regression: gfortran inherited Unix's cc/cxx variant realization, so
    Fortran debug/release variants silently did nothing (the zero-effect
    rule in docs/presets.md "Preset application" would now raise instead).
    """

    def test_debug_variant_targets_fc(self, test_project):  # noqa: F811
        from pcons.toolchains.gfortran import GfortranToolchain

        env = _make_fortran_env()
        apply_variant(GfortranToolchain(), env, "debug")

        assert "-O0" in env.fc.flags
        assert "-g" in env.fc.flags

    def test_release_variant_targets_fc(self, test_project):  # noqa: F811
        from pcons.toolchains.gfortran import GfortranToolchain

        env = _make_fortran_env()
        apply_variant(GfortranToolchain(), env, "release")

        assert "-O2" in env.fc.flags
        assert "NDEBUG" in env.fc.defines


def test_hardened_follows_a_cross_targets_abi(tmp_path, monkeypatch) -> None:
    """clang cross-building for the MSVC ABI gets Control Flow Guard, as on
    Windows, not MinGW's linker flags: the target decides, not the host."""
    from pcons.core.project import Project
    from pcons.toolchains import unix as unix_mod
    from pcons.toolchains.presets import CrossPreset
    from pcons.tools.toolchain import toolchain_registry

    monkeypatch.setattr(unix_mod, "target_triple", lambda compiler: None)
    entry = toolchain_registry.get("llvm")
    assert entry is not None
    env = Project("h", root_dir=tmp_path).Environment(
        toolchain=entry.create_toolchain()
    )
    env.apply_cross_preset(
        CrossPreset(name="win", arch="x86_64", triple="x86_64-pc-windows-msvc")
    )
    env.apply_preset("hardened")
    assert "-cfguard" in env.cc.flags
    assert "-Wl,/guard:cf" in env.link.flags
