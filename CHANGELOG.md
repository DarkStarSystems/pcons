# Changelog

All notable changes to pcons will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`project.Object(env, source)`** compiles one source to one object file,
  as SCons's `env.Object()` does, and returns a `Target` that can be a
  source of a program or library, or be installed. The environment's
  compiler for the source's suffix compiles it, with the target's own usage
  requirements. Unnamed, the object goes in `obj.object/`; `name=` names
  the target, and puts the object in `obj.<name>.object/`. See
  `examples/103_object`.
- **Pcons uses the ninja Visual Studio bundles.** On Windows, when `ninja`
  isn't on `PATH`, pcons runs the one VS 2019 and later install with their
  C++ CMake tools, which the "Desktop development with C++" workload
  includes. A machine with only Visual Studio builds without installing
  ninja.

### Fixed

- `env.cxx.set_standard()` replaces the standard already set, as
  `set_exceptions()` does. An environment cloned from one set to C++17 and
  then set to C++20 used to compile with both `-std=c++17` and `-std=c++20`
  (MSVC warned D9025 on every compile).
- `pcons test` on Windows starts each test far faster: it resumes the
  suspended test process with one call instead of finding its thread in a
  snapshot of every thread on the system, which took tens of milliseconds
  per test and much longer with many tests starting at once (5-10 s per
  test at `-j32` on a 32-core machine).
- Two object libraries compiling one source with the same flags share one
  object. pcons used to refuse the build as two targets producing one file.
- On Windows, a build directory's remembered settings (`KEY=value`
  variables, variant, generator) are kept when its source directory's drive
  letter appears in the other case, as `E:` and `e:` do from different
  shells. pcons used to take it for another source tree and start fresh.
- Makefiles rebuild what includes a header when it changes, with MSVC and
  clang-cl too. They report headers as `/showIncludes` lines, which ninja
  reads but make can't, so make knew only the sources: editing a header
  rebuilt nothing. Each such compile now runs through a small script that
  writes the headers to a depfile, as `gcc -MMD` does, and keeps those
  lines off the console.
- Makefiles build on Windows with MSYS2's `make`. MSYS rewrote MSVC's
  `/flags` as file paths (`/showIncludes` became `C:\msys64\showIncludes`),
  and couldn't find a tool the build made, such as a code generator, in
  the build directory.

## [0.34.0] - 2026-12-01

### Added

- **Inno Setup installers.** `windows.create_inno_setup()` (or
  `project.InnoSetup()`) compiles an Inno Setup script into a setup `.exe`
  as a build step. It stages `sources` for the script as `{#StagingDir}`,
  passes `defines` as `{#Name}` (files as absolute paths, tracked as
  inputs), and decides the output's name. Inno Setup installs where MSIX
  can't, such as plugin folders other programs share. See
  `examples/100_inno_setup`.
- **MSIX packages can have an icon.** `create_msix(icon=...)` takes a square
  `.png`, or an `.ico` whose largest PNG entry is used, and stages it as the
  package's logos. Windows shows them in the Start menu and on the taskbar.
  Previously every package had a blank 1x1 placeholder icon. The user guide
  now explains how this icon differs from the `.exe`'s own icon, which comes
  from a `.rc` file. Examples 11 and 19 show both.
- **Dynamic versions in the Python build backend.** With
  `dynamic = ["version"]`, the version comes from a function you give in
  `[tool.pcons] version-provider = "module:function"`, such as one that
  reads a git tag. The sdist records it in `PKG-INFO`. See "Dynamic
  version" in the user guide and `examples/50_pyproject`. (#294)
- **Precompiled headers.** `target.set_option("precompile_headers",
  ["src/common.h", "<vector>"])` compiles the headers once per target and
  language, with the flags its sources compile with, and includes them ahead
  of every C and C++ source. Another target can reuse them by setting the
  option to that target; a mismatch in defines or flags is an error when
  pcons runs. GCC, clang, MSVC and clang-cl. `PCONS_PRECOMPILE_HEADERS=0`
  turns them off. See `examples/102_precompiled_headers`.
- **An in-tree target can answer `find_package()`.**
  `project.provide_package("zlib", zlib, version="1.3.1")` makes every
  `find_package("zlib")` in the build return your vendored zlib, ahead of
  any finder, so another vendored project's script finds it without changes.
  A lookup's version requirement is checked against `version=`. Calling it
  after another script already looked the name up is an error, but your own
  script can fall back to it when its `find_package(..., required=False)`
  found nothing. See
  `examples/101_provided_package`. (#311)

### Fixed

- A finder added with `add_package_finder()` is used by `find_package()` in
  subdirectory scripts too, and a package found twice in one environment is
  one target. A subdirectory script used to search only pkg-config and the
  system, and got a target of its own. Finders added nearer the top are
  tried first, so one a vendored project adds answers only what yours don't.
- `create_msix(processor_architecture=...)` reaches the package manifest;
  every package used to claim `x64`.
- `create_appx()` takes every `create_msix()` option (`executable`,
  `depends`, `icon`, signing), and a signed AppX package is named
  `.signed.appx`, not `.signed.msix`.
- The Rust examples (43 and 44) link `synchronization` on Windows, which
  Rust's standard library now needs for `WaitOnAddress`. Add it if you
  copied their list of Windows libraries.
- pcons-fetch extracts symbolic and hard links that stay inside the archive's
  own tree, such as TinyUSB's `CLAUDE.md -> AGENTS.md`. It still refuses a
  link that leads out, even through another link. Where the OS can't make a
  symbolic link, as on Windows without the privilege, the link becomes a
  copy of its target. (#297)
- pcons-fetch clones a git dependency pinned to a commit without its history's
  files, so it downloads only that commit's files. Tags are still there for
  `git describe`. (#298)
- Removing a project's last `Test` removes `tests.json`, so `pcons test` no
  longer runs the old tests. Graph generators no longer write a `tests.json`
  next to their output. (#292)
- `pcons test --junit` keeps both output streams of a test that fails, errors
  or times out: the failure text has stdout then stderr, and the test case
  gets `<system-out>` and `<system-err>`. Before, stderr hid stdout. (#296)
- In a git checkout, the Python build backend's sdist holds only the files
  git tracks, so ignored files such as `.env` or a second build directory
  stay out. Outside git it ships the whole tree, as before. (#293)
- When an editable install was built in an isolated environment, the default
  for uv and pip, regenerating `build.ninja` after the install now says why
  it can't and how to fix it, instead of failing with "No such file or
  directory" or "No module named pcons". (#299)
- A test's `timeout` kills every process the test started, not just the
  test. Before, a child left holding the test's output hung `pcons test` on
  Windows, and kept running on Linux and macOS. Ctrl-C and `SIGTERM` still
  reach the tests. (#301)
- A test that times out keeps what it printed. On Linux and macOS its
  output was lost. (#300)
- A test whose output isn't valid text no longer crashes `pcons test`. The
  bytes that can't be decoded show as `�`.
- Strict pyright no longer reports `get_var` as partially unknown. (#295)
- An sdist built from an unpacked sdist has one `PKG-INFO`, not two.

### Contributors

- Sylvain Garcia (@Garcia6l20): #308, #309 and #310, and raised #292–#301

## [0.33.0] - 2026-11-14

### Added

- Python 3.15 is supported and tested.
- pcons ships a `py.typed` marker, so mypy checks build scripts against
  pcons's own types. Without it mypy skipped pcons entirely.
- Releases on PyPI carry attestations, so PyPI's security tab shows where
  each file was built and published from.

## [0.32.0] - 2026-11-01

### Added

- `dll.set_option("import_library", False)` for a Windows DLL that exports
  nothing, such as a resource-only DLL: link.exe writes no import library
  for it, so declaring one made the DLL relink on every build. Linking
  against such a DLL is an error that says why. See
  `examples/99_resource_dll`.
- `lib.set_option("whole_archive", True)` links every object of a static
  library into whatever links it, including ones nothing references, such
  as a plugin that registers itself. See `examples/98_whole_archive`.
- `env.use_include_what_you_use()` runs include-what-you-use alongside
  each C and C++ compile, as `use_clang_tidy()` runs clang-tidy, to report
  `#include`s a source doesn't need or is missing.
- `target.set_option("max_jobs", N)` lets at most N of a target's build
  steps run at once, for compiles that need lots of memory.
- Compiler warnings and errors are colored under Ninja, for GCC, Clang,
  clang-cl, gfortran and flang. Logs and CI output stay plain text; set
  `NO_COLOR` to turn colors off, or `FORCE_COLOR` to get them with n2. See
  [Colored Diagnostics](https://pcons.readthedocs.io/en/latest/user-guide/#colored-diagnostics).
- Conan dependencies for cross builds: `ConanFinder.sync_profile(env=env)`
  describes the platform a cross preset builds for (Linux, Android, iOS,
  bare metal), so Conan builds the dependencies for it with the
  environment's compiler and target flags.

### Changed

- MSVC and clang-cl compile C++ with standard exceptions (`/EHsc`), as
  CMake and Visual Studio projects do. They compiled without unwinding, so
  a thrown exception skipped destructors. `env.cxx.set_exceptions("none")`
  turns them off on every compiler (`-fno-exceptions` with GCC and Clang),
  and `"async"` is MSVC's `/EHa`. See [C++ Exceptions](https://pcons.readthedocs.io/en/latest/user-guide/#c-exceptions).
- A found package's headers are system headers by default
  (`find_package()`, `ImportedTarget.from_package()`, `env.use()`), as
  CMake makes an imported target's, so they don't set off your warnings
  or `-Werror`. `system=False` turns that off. A directory the compiler
  searches anyway, such as `/usr/include`, is left out of the system
  includes, so GCC's C++ headers keep working.

### Removed

- `toolchain.configure()`, deprecated in 0.31: it did nothing. Delete the
  call.

### Fixed

- On macOS and Linux, a static library is written afresh each time it's
  rebuilt. `ar` updated the old archive in place, which kept the objects
  of removed sources and failed on a macOS universal (fat) archive.
- A configure check whose compiler can't compile anything (missing,
  crashed, or given broken flags) stops configure with the compiler's
  error. It used to answer "no", or `None` from `check_type_size()`, and
  the build was configured on that.
- `pcons test -V` shows what a failed test printed to stdout, where
  gtest, Catch2 and doctest report failures; it showed only stderr. A
  failed test's line in the summary gives its exit code, or the signal
  that killed it, and each test keeps one number from start to finish.
- MSVC finds headers in system include directories: cl.exe ignores
  `/external:I` without `/external:W0`, which it never got.
- A program linking a static library now gets the libraries of packages
  that library links privately (`link_private()`), which it needs since
  the archive doesn't contain them. It failed to link.
- The Conan profile follows the compilers the build uses, `$CC`/`$CXX`
  included. With `CXX=g++-16` on macOS it said apple-clang, and Conan
  built the dependencies with Apple clang.
- `ConanFinder.pkgconfig_dir` names the directory the `.pc` files are in
  for a recipe using `cmake_layout`.
- On macOS, a program that GCC or gfortran links no longer gets
  `@loader_path` twice, which made ld64 warn "duplicate -rpath".
- `build.ninja` stays relocatable with C++20 modules and with
  `CargoBuild`: the module scan's include directories and cargo's
  paths are written relative to the build, as the compiles' are.
- The "not relocatable" warning names the path and the target whose
  command has it, and shortens a long flag.
- A toolchain asked for by name, or in a preference list, takes the
  compiler `$CC`, `$CXX`, `$FC`, `$CUDACXX` or `$SWIFTC` chooses, even
  when only a versioned one such as `gcc-16` is installed. It used to need
  the plain command (`gcc`) on PATH as well, and on macOS refused gcc
  because `/usr/bin/gcc` is Apple clang. `find_cuda_toolchain()` follows
  `$CUDACXX` too.
- Conan builds tools a dependency needs to build (flex, m4, protoc) with
  this machine's usual compiler, not the build's. Building with Homebrew
  GCC on macOS gave a `flex` that couldn't run `m4`, and libpq failed.

## [0.31.0] - 2026-10-21

Fortran is a first-class language now. LLVM flang and Intel ifx join
gfortran, all three build on Windows too, and mixing Fortran with C and
C++ in one program just works: each compiler gets its own flags for the
variant and every preset, the right driver links the program, and each
language's runtime comes along. Fortran include files, submodules and
configure checks work too, and `pcons explain` shows how a mixed program
links and why. The new [Fortran page](https://pcons.readthedocs.io/en/latest/fortran/)
in the docs has the details. The mixed-toolchain rework changes a few
things for C and C++ builds as well, so read "Changed" before you
upgrade.

### Added

- `pcons explain` says how a mixed-language program links: which
  compiler's driver links it and why (`cxx leads fortran`, or `overridden
  by link_language`), and each runtime library, directory or rpath the
  link adds, with the compiler whose objects need it
  (`lib gfortran <- gfortran (fortran)`).
- A test's `args` can name files: a `Target` is the file it builds, which
  the test then depends on, and a `Path` is a file in the source tree.
  Each is written as the test sees it from where it runs, so a test can
  run a script that drives a built program, like Meson's `test()` with an
  executable among its arguments.
- A program or shared library that links the build's own shared libraries
  runs from the build tree on Linux and macOS, with no `LD_LIBRARY_PATH` or
  `DYLD_LIBRARY_PATH`: it gets an rpath to each library's directory,
  relative to itself, as CMake and Meson give one. A C program linking a
  Fortran shared library didn't load on macOS before. Turn it off with
  `target.set_option("build_rpath", False)`.
- `env.set_runtime_linkage("static")` links the language runtimes
  statically: `/MT` (`/MTd` under `debug`) for MSVC, clang-cl and ifx,
  `-static-libgcc -static-libstdc++` for GCC, and each other compiler's
  own way. The default stays `"shared"`. It applies to every compiler in
  the environment, or raises, as clang on Apple's platforms does. The
  Conan profile follows it (`compiler.runtime=static`).
- LLVM flang (21 or newer) and Intel ifx join gfortran as Fortran
  toolchains: `toolchain="flang"` or `"ifx"`, or `toolchain="fortran"` to
  find whichever is installed (gfortran first). `$FC` steers that choice,
  like `$CC`/`$CXX` for C/C++. Mixed C++/Fortran builds link each
  compiler's own runtime.
- Fortran builds on Windows, with all three compilers: MinGW gfortran,
  and flang and ifx (MSVC ABI, so they mix with MSVC and clang-cl C++).
- A flang that can't find its intrinsic modules (Visual Studio's bundled
  `flang.exe`) doesn't count as available; pcons warns and looks further.
- `env.add_toolchain()` picks a toolchain whose ABI matches the
  environment's primary one: on Windows, `"fortran"` beside MSVC or
  clang-cl finds flang or ifx rather than MinGW gfortran, and `"c"` beside
  gfortran finds MinGW gcc. An incompatible toolchain, named or chosen
  with `$FC`/`$CC`/`$CXX`, is an error naming the ones that would fit.
  Toolchains declare their ABI with the `abi` property; undeclared (None)
  matches anything. clang and flang report theirs from their target
  triple, so MSYS2's clang64 compilers count as MinGW.
- `project.Test(..., skip_returncode=77)`: a test that exits with that code
  is reported as skipped, not failed, like CTest's `SKIP_RETURN_CODE`. For
  tests that can tell only at run time that they can't run.
- The `pyproject.toml` build backend builds real packages. It takes the
  usual `[project]` fields (description, readme, license and
  license-files, authors, keywords, classifiers, urls, scripts,
  entry-points and the rest) and writes Metadata-Version 2.4. Before,
  any of them made the build fail. `[tool.pcons]` gains `build-dir`,
  and `jobs` (or `-C jobs=N`) caps ninja's parallelism. (#215)

### Changed

- A custom toolchain realizes a variant, a target arch, a cross target or
  a feature preset only through `make_variant_preset()`,
  `make_arch_preset()`, `make_target_preset()` or `make_feature_preset()`.
  pcons no longer calls a toolchain's `apply_variant()`,
  `apply_target_arch()`, `apply_cross_preset()` or `apply_preset()`, and a
  toolchain that still defines one is an error saying which to override
  instead. `env.set_target_arch()` no longer takes keyword arguments, which
  no toolchain read.
- A custom toolchain needs no `_configure_tools()` and its tools no
  `configure()`: pcons never called them. It gets its tools from the
  registry's `tool_classes`, or from the finder that makes it.
  `Configure.find_toolchain()` and `Configure.register_toolchain()` are
  gone.
- Static and object libraries compile as position-independent code on
  Linux, Android and the BSDs, so they can go into a shared library, as
  Meson builds them. Before, linking one into a shared library failed with
  `recompile with -fPIC`. `target.set_option("pic", False)` opts a library
  out.
- A Swift shared library builds on Linux: pcons passed swiftc `-fPIC`,
  which it rejects. Its code is always position-independent.
- A bare-metal triple (`arm-none-eabi`, `aarch64-none-elf`) means a
  bare-metal platform, not the host, so a firmware build on Linux doesn't
  get the host's conventions.
- **Presets, variants and linking in environments with several
  toolchains (`add_toolchain()`) were reworked**, on an intent-based model
  internally, so that each compiler gets its own toolchain's flags and the
  result doesn't depend on the order of the calls. The changes you may
  notice follow.
- **A feature preset applies to every compiler in the environment, or
  raises.** With clang and flang, `apply_preset("sanitize")` is an error
  naming flang, which has no sanitizer: sanitizing only the C and C++
  sources isn't a sanitized build. Compile the sources it can't take in a
  clone of the environment made before the preset, with
  `target.add_sources(sources, env=clone)`.
  `env.has_preset()` says whether `apply_preset()` would raise.
- Each compiler has its own flags for each built-in feature preset,
  checked against the real compilers. gfortran now has all of GCC's (`sanitize`,
  `lto`, `hardened`, `pthread`, `profile`). ifx gains `sanitize` (address
  only), `profile`, `hardened` and, on Linux, `lto` and `pthread`. Swift
  gains `sanitize`, `lto`, `coverage` and `hardened`, and CUDA has a table
  of its own on `nvcc` (no `lto`, so `lto` beside CUDA raises). flang's `warnings` is now a deliberate no-op, since
  its `-Wall` did nothing but warn, and it gains `lto` and `pthread`.
- **A program is linked by the driver of its strongest language, in one
  order for every environment: C++, then C, then Fortran** (Meson's
  order), since a C or C++ driver can take the Fortran runtime as
  libraries. So with gfortran primary and gcc added, a program with C++
  objects now links with `g++` and the Fortran runtime, as it does with
  gcc primary; before, it was `gfortran` and `-lstdc++`. A Fortran-only
  program in a C or C++ environment links with the Fortran compiler, with
  its own flags for the variant and presets (ifx's `-qopenmp`, not gcc's
  `-fopenmp`). `target.link_language = "fortran"` picks the driver for one
  target, like CMake's `LINKER_LANGUAGE`: an ifx Fortran main program with
  C or C++ helpers needs it, since ifx's `main` is in its runtime.
- A shared library no longer counts toward the link language: it's
  linked already, with its own runtime, so a C program linking only a C++
  shared library links with the C driver. Static libraries count, as in
  CMake.
- `PackageDescription.languages` says what a package's libraries are
  built from (`["cxx"]`). A link that pulls in a C++ package then gets the
  C++ runtime, from the environment's C++ toolchain or, with none, from
  the driver. Its compile flags reach only the compilers of those
  languages, the C family when it declares none: a package's `-pthread`
  no longer reaches gfortran or nvcc (which rejects it) when the package
  is linked as a target, as it already didn't with `env.use()`.
- `ConanFinder.sync_profile(env=env)` takes the environment's C/C++
  toolchain, which in a Fortran-primary environment isn't the primary one,
  and the C++ standard `env.cxx.set_standard()` set.
- A `Command`'s plain-string flags are passed as written. Before, one
  starting like a path flag of a toolchain in the project (`-Iinclude`)
  had its path rewritten. Put a path in a command as a `Path` or a node,
  and pcons writes it for where the command runs.

### Deprecated

- `toolchain.configure(config)` does nothing, and never did. A script
  that calls it gets a warning; delete the call. Pcons 0.32 removes it.

### Removed

- `pcons.contrib.platform`. Its helpers described the machine running
  pcons, not the platform being built for, so they gave the wrong answer
  in a cross build. Use `env.target` (`env.target.is_macos`,
  `env.target.shared_lib_suffix`) for the platform a build is for, and
  `pcons.get_platform()` for the machine running pcons.
- `env.Glob()`, a placeholder that globbed from the current directory
  rather than the script's, and `project.print_targets()`; `pcons explain`
  shows the targets.

### Fixed

- `pcons-fetch` builds an autotools release tarball. Extraction dropped the
  files' executable bits, so `configure` couldn't run, and the default
  `.deps` gave it a relative `--prefix`, which configure rejects.
- `pcons-fetch` fails cleanly, without a traceback, when a download fails
  or git or autoreconf is missing. It no longer reuses a half-extracted
  archive or a clone left at the wrong commit, builds and installs CMake's
  Release configuration with Visual Studio too, and `clean --all` removes
  git clones on Windows.
- A Swift static library built for Windows from another platform gets the
  `-static` its importers need; it was decided by the build machine.
- A toolchain preference list, such as `toolchain=["llvm", "msvc"]`, passes
  over a toolchain that `$CC`, `$CXX` or `$FC` contradicts and takes the
  next one: `CC=cl` builds with MSVC. Before, it stopped at `llvm` with an
  error.
- A DLL linked with an import library (MSVC, clang-cl, flang and ifx on
  Windows) no longer relinks on every build after its objects are rebuilt
  with the same exports. link.exe leaves such an import library alone, and
  ninja took it for out of date; the relink then failed with `LNK1104`
  while a program had the DLL loaded.
- On Windows, a source outside the project (from a package cache, say)
  compiles to an object under the build directory, as on Linux and macOS.
  Before, its object was written beside the source, inside that other
  directory.
- `pcons test` skips everything below a failed test in a `depends_on`
  chain, as documented. Before, a test whose dependency was skipped (for
  a failed dependency of its own) still ran.
- `pcons test`'s pass rate counts only the tests that ran, as CTest's
  does: "100% tests passed, 0 tests failed out of 5 (2 skipped)". Skipped
  tests used to count against it.
- Editing a file a Fortran source includes, with `#include` or `INCLUDE`,
  now recompiles that source; before, nothing did. A module declared or
  used in an included file now counts too, so an interface header's
  `USE` orders the compile after that module.
- Configure checks work with Fortran: `ToolChecks(config, env, "fc")` runs
  `check_flag()` and `try_compile()` with the Fortran compiler. Before, the
  probe was written as C++, so every Fortran check failed. ifx's checks now
  reject an option it would only warn about, as `-Werror` does for the
  others, and the header, type, function and macro checks raise for a tool
  that doesn't compile C rather than report a wrong answer.
- flang links shared libraries and frameworks on macOS. Its driver takes
  none of `-dynamiclib`, `-framework` and `-F`, so those links failed.
  GNU-style drivers now link every shared library with `-shared`, and pass
  frameworks and their directories to the linker as
  `-Wl,-framework,<name>` and `-Wl,-F<dir>`.
- A relative directory in a tool's list (`env.cc.includes`,
  `system_includes`, `env.link.libdirs`, `frameworkdirs`) is read from the
  directory of the script that adds it, like `sources=`. Under
  `add_subdirectory` it was read from the top directory, so
  `env.cc.includes.append("include")` missed the subdirectory's headers.
  These entries now read back as absolute paths.
- On macOS, the `openmp` preset gives each compiler its own flags. With
  `$CC` naming Homebrew's clang and C++ left to Apple's, the C compiler
  got Apple clang's `-Xclang -fopenmp` and Homebrew's `libomp` too.
- The `hardened` preset links on macOS and Windows. GCC's and clang's
  `-Wl,-z,relro,-z,now` are for ELF, and macOS's and MinGW's linkers
  reject them. On macOS it's now the compile flags without `-fPIE`, since
  programs there are position-independent already. MinGW links with
  `-Wl,--dynamicbase,--nxcompat`, and clang for the MSVC ABI adds Control
  Flow Guard, as MSVC's `hardened` does. The flags follow the platform
  being built for, so apply a cross preset first; applying one after
  `hardened` raises.
- A program with CUDA objects links the CUDA runtime. Before, the C++
  driver linking it didn't know to, so every link failed with undefined
  `cudaMalloc`, `__cudaRegisterFunction` and the like. It's the static
  runtime by default, as with nvcc and CMake; `env.cuda.runtime =
  "shared"` links the shared one, and `"none"` neither.
- On Windows, nvcc's host compiles use the C runtime pcons' MSVC builds
  do (`/MD`, `/MDd` under `debug`, or `/MT` with
  `set_runtime_linkage("static")`). They used `cl.exe`'s default, the
  static one, so CUDA and C++ objects disagreed.
- A program with ifx objects links with `sanitize` beside MSVC or
  clang-cl. ifx's objects don't name the AddressSanitizer runtime, and
  only ifx's own preset linked it, so a program linked by MSVC's or
  clang-cl's linker had none unless C or C++ objects brought it. The
  linker now adds the one it uses.
- clang-cl's `sanitize` links. Its AddressSanitizer objects don't name
  their runtime, and pcons links with lld-link (or link.exe), not
  clang-cl, so every sanitized link failed with undefined `__asan_*`
  symbols. The link now gets the runtime libraries clang-cl's own driver
  would add, as it lists them (`-###`), since they change between LLVM
  releases and with the C runtime. `openmp`'s libomp comes the same way.
- MSVC link options that start with `/I` reach link.exe as written. pcons
  read them as cl's `/I` with a path, so `/INCREMENTAL:NO` in
  `env.link.flags` came out as `/I../NCREMENTAL:NO`, which link.exe
  ignores with a warning. Each tool's command line is now checked only for
  the path flags that tool takes: `/LIBPATH:` on a link line, `/I` on a
  compile line. Before, every command was checked for the path flags of
  every toolchain in the project.
- The Makefile generator rewrites the paths in flags written as plain
  text, as the ninja generator does. `-Iinclude` in `env.cc.flags` reached
  the compiler as written, and make runs in the build directory, so the
  compiler looked for `build/include`.
- clang for the MSVC ABI (LLVM's own Windows builds) uses the DLL C
  runtime, as pcons' MSVC, clang-cl, flang and ifx builds do:
  `-fms-runtime-lib=dll`, `dll_dbg` under `debug`. It used clang's
  default, the static runtime, so a program mixing its objects with
  flang's or ifx's got both (`LNK4098`), and it didn't match the
  `compiler.runtime=dynamic` pcons gives Conan for clang.
- Fortran submodules are compiled after the module (or submodule) they
  extend. Before, nothing ordered them, and a separate module procedure
  with a prefix (`module pure function f()`) was read as a module named
  `pure`.
- In a target with both C and C++ sources, each source now gets its own
  compiler's environment includes and defines: `env.cc.includes` for C,
  `env.cxx.includes` for C++. Before, every source got one compiler's,
  and which one depended on internal ordering. **This can break a build
  that set a path on only one of them and worked by luck:** set it on
  both, or on the target (`target.private.include_dirs`), which applies to
  every source.
- A toolchain added with `add_toolchain()` gets everything the script
  already asked for: the variant, features, cross target and C++
  standard, as if it had been added first. Before, its tools kept the
  toolchain's defaults (no `-O0 -g` for an added Fortran compiler under
  `debug`), and a cross target applied first left its sources built for
  the host.
- `set_variant()` on an environment with two toolchains applied only the
  last one's flags: with C++ and Fortran together, `debug` left the C++
  compiles without `-O0 -g`.
- A Fortran-primary environment no longer compiles C and C++ sources
  itself (GNU-style, even beside clang-cl); the C/C++ toolchain added to
  it does.
- `$FC` (or any other variable a toolchain added with `add_toolchain()`
  honors) no longer replaces the primary toolchain's tools: with C++
  primary and Fortran added, `FC=gfortran-15` changed the link driver to
  gfortran.
- A toolchain's variant, feature, C++-standard and cross-target flags now
  reach only the tools it brought into the environment. Before, on Windows
  with flang primary and clang-cl added, `set_variant("debug")` handed
  flang's link driver link.exe's `/DEBUG`, which flang read as a file, and
  gcc with gfortran put `-ffast-math` and `-flto` on the link twice.
- A cross preset retargets flang's Fortran sources too (`--target=` on
  `fc`), and with gfortran a preset needs a cross gfortran in its
  `tool_cmds`. Before, Fortran sources were silently built for the host.
  `set_target_arch()` with gfortran, flang, Swift or Linux ifx is an
  error, since none of them retargets the CPU by flag, and so is one other
  than the host's with CUDA.
- A CUDA shared library on Linux compiles with nvcc's own
  `-Xcompiler=-fPIC`, not gcc's bare `-fPIC`, which nvcc rejects.
- clang and flang targeting the MSVC ABI write a PDB for a debug build:
  the link now gets `-g` too.
- A program linking a static library built in another environment gets
  what that library's objects need: a Fortran program linking a C++
  archive gets the C++ runtime, and a C program linking a Fortran one the
  Fortran runtime. Before, the link failed with undefined symbols.
- ifx on Linux gets its own `-qopenmp` for `openmp`, not `-fopenmp`.
- A C or C++ program linking Swift objects on Linux gets what swiftc's
  own driver would add: `swiftrt.o`, an rpath to the Swift runtime, and
  the Swift libraries its objects autolink. Before, a debug build failed
  to link, and a release one could link with Swift's runtime metadata
  never registered, so casts to a protocol failed at run time. On macOS
  it gets the `/usr/lib/swift` rpath that older deployment targets need.
- Objects built with a feature get its runtime whichever driver links
  them: gfortran's `coverage` objects get libgcov under clang++, and
  ifx's `openmp` objects Intel's OpenMP runtime under g++.
- clang targeting the MSVC ABI beside ifx links a Fortran program as a
  console program (`-Wl,/SUBSYSTEM:CONSOLE`). Before, link.exe failed with
  `LNK1561`, since ifx's `main` is in its runtime.
- A shared library linked by clang or flang for the MSVC ABI comes with
  its import library (`foo.lib`), and that is what targets linking it
  take. Before, they were given `foo.dll`, which link.exe rejects
  (LNK1107). `exported_symbols` now works for these links too, as a
  `.def` file; before, it only warned.
- A Fortran source added with `add_sources(env=...)` writes its modules
  to that environment's module directory, which pcons now creates, and the
  build's dependency scan looks for them there. Before, the scan assumed
  the target's own directory.

- The gcc toolchain archives with `gcc-ar` instead of `ar`, so static
  libraries built with the `lto` preset get a symbol index even when
  binutils can't find GCC's LTO plugin. A `$CC`/`$CXX` driver or a cross
  preset's drivers bring their own (`g++-16` → `gcc-ar-16`); `$AR` still
  wins (#214).
- On Windows without Developer Mode, every generate warned that it couldn't
  create the root `compile_commands.json` symlink. Pcons now skips the link
  quietly and explains why under `-v` (#217).
- A directory in `output_name` works for libraries: `output_name =
  "lib/foo"` on a shared library writes `lib/libfoo.so` (`lib/libfoo.dylib`,
  `lib/foo.dll` and `lib/foo.lib`). The prefix and suffix go on the file's
  own name; before, the `lib` went in front of the directory
  (`liblib/foo.so`). An `output_prefix` with a directory in it still works
  as before.
- A mistake in a build script, such as a toolchain that isn't installed
  or a `$FC` that contradicts the toolchain asked for, is reported in one
  line after the script line that led to it (`pcons-build.py:12: ...`),
  not with a Python traceback that made it look like a crash. Pcons's
  errors are still the exceptions they were, so `except RuntimeError`
  keeps working, and a bug in pcons itself still shows its traceback.
- A wheel build no longer shares saved settings with a plain `pcons`
  run in the same directory: after `uv sync`, `pcons` used the packaging
  settings, and the backend used your variant. An editable install under
  build isolation warns that the next regen will fail. (#215)
- `import std;` with clang and libc++ works on Debian and Ubuntu (Ubuntu
  26.04's clang 21, for one). Clang there reports a copy of
  `libc++.modules.json` whose paths lead nowhere
  ([llvm#172497](https://github.com/llvm/llvm-project/issues/172497)),
  so pcons reads the one in clang's own `lib` directory.

### Contributors

- Sylvain Garcia (@Garcia6l20): #215 (the `pyproject.toml` backend), and
  raised #213

## [0.30.0] - 2026-09-27

Big release this time! You can write builders as Python functions
(`env.PyBuilder`), paths in subdirectory scripts work as expected
(they're relative to the script), and you don't have to name targets
just to avoid identity conflicts. Plus lots more. A few breaking
changes though, so read the release notes thoroughly.

### Added

- **`env.PyBuilder()`** turns a Python function in the build script into a
  builder: each call makes one build edge that runs the function at build
  time as `fn(targets, sources, **kwargs)`. A keyword may be a `Target` or a
  file node, which the function gets as paths (and the edge reruns when it
  changes), or `Subst("$cc.flags")`, the flags the build settled on.
  `emitter=` works out an edge's targets at resolve, so a call can leave out
  `target=`. With `discovers=True` the function returns the files it read,
  `{"inputs": [...]}`, and the edge reruns when one changes. See "Python
  Functions as Build Steps" in the user guide, and examples 90 to 92.
  (#191, #196)

- `env.Command()`'s `target=`, `source=` and list-form command tokens may be
  callables, called at resolve, so a command can name its output after
  another target's real file name. (#196)

- `add_subdirectory(..., build_tier="manual")` includes someone else's project
  as a dependency: nothing it declares goes into a wider tier than that, its
  own `Default()` included, so its targets build only when something needs them
  or you ask (CMake's `EXCLUDE_FROM_ALL`). `"all"` keeps them in `ninja all`.
  A `Default()` of yours can still name them. (#170, raised by Sylvain Garcia)

- `add_subdirectory(..., imports={...})` hands objects down to an included
  script, which reads them as `project.imports["icons"]`: targets,
  environments, paths, anything a directory needs from its parent or from a
  sibling. Built standalone it gets an empty mapping, so a script that does
  both reads `project.imports.get(...)`.
- `env.Command(depfile=...)` takes a path as well as a suffix, for a tool
  that names its depfile itself: `depfile=".d"` still means `<target>.d`,
  and anything else is the file's own path, written like `target=`.

- `target.output_filename` names the file a target writes, exactly: no
  toolchain prefix, no platform suffix. For a plugin or a bundle whose host
  dictates the name, `plugin.output_filename = "myplugin.ofx"` says in one
  line what `output_name` plus `output_prefix` plus `output_suffix` took
  three to say. Setting it alongside any of those three is an error. A
  Windows import library still follows the same stem
  (`myplugin.lib`). (#148)

- `pcons explain` shows a target's frameworks and framework directories in
  its requirements table, attributed like its libraries.

### Changed

- A `Default()` call in a subdirectory's script trims only that subdirectory's
  products; it no longer demotes everything else in the tree. A top-level
  `Default()` still governs the whole project.

- `name=` is optional and keyword-only on `Command`,
  `Install`, `InstallAs`, `InstallDir`, `OverlayDir`, `Tarfile`, `Zipfile`,
  `android_apk()`, `sign_apk()` and `create_universal_binary()`. A name is
  used as the target's identity, like `Program`'s: `get_target()`,
  `Default()`, `pcons build` and `sub::name@env` from another build script
  all can use it. Otherwise, targets can stay anonymous; they get labelled
  by what they build (`gen/config.h`, `install_lib`, a test's own name).
  Labels needn't be unique, installs into one directory are no longer
  renamed `install_lib_1`, and two tests may share a name.
  `project.Command(name, env, ...)` takes `name=` as a keyword now. (#194)

- `pcons build <name>` builds a named target into the expected dir: pcons
  translates `name`, `name@env` or `project::name@env` into output paths
  before ninja or make sees them. Ambiguous names are reported as such.
  Shell completion also is updated to list all usable names.

- `pcons info --targets` lists named and anonymous targets separately, so it
  only offers the correct names. `pcons explain <label>` shows every target
  with that label.

- `pcons_metadata.json` is at schema 4: every target has an `id` (unique in
  the file, stable across runs) and an `anonymous` flag, and `dependencies`
  lists ids rather than names. Plugins that read it need to follow.

- `Target` equality and hashing are object identity, not the qualified name,
  and the Xcode generator no longer refuses a project whose targets share a
  name: it gives each one a display name of its own.

- Every successful ninja build now checks that it converged, not only one
  under `--watch`: pcons asks ninja whether it still has work to do and
  warns if so, naming the outputs. A command that never writes the output
  it declares used to rerun silently on every build. `--no-converge-check`
  turns it off. (#174)

- A Qt target declared in a subdirectory now generates into the proper subdir
  `build/<subdir>/qt.<name>/`. Anything
  naming the old path (a `.gitignore` entry, an install rule, an IDE
  search path) needs updating. (#172)

- An `env.Command(cwd=...)` edge's paths in a Makefile are relative to its
  cwd, as they already were in `build.ninja`, rather than absolute.

- A destination inside the project but outside the build directory (an
  install or overlay into `dist/`, say) is written relative to the project
  top, so the build files stay relocatable. Its stamp is renamed to match,
  so such a copy runs once more after upgrading. (#210)

- `link()` now errors on a string only when it contains a directory
  separator. Other incorrect lib name strings (e.g. passing full
  filenames instead of lib names) are handled by each toolchain. This
  allows the `-l:libfoo.a` GNU linker format.

**Object directories carry the kind of target** (#197)

A library's objects now go in `obj.<name>.static/`, `obj.<name>.shared/`,
`obj.<name>.object/` or `obj.<name>.metal/`. A program's stay in
`obj.<name>/`. A Qt target's generated sources follow its objects, so a
`QtSharedLibrary` generates into `qt.<name>.shared/` and a `QtQmlModule` or
`QtTranslations` into `qt.<name>.object/`. Per-target files the link step
reads, like the `exported_symbols` list, moved into the object directory
too. Anything pointing at the old paths needs updating: a `.gitignore`
entry, an IDE search path, a script that reads an object.

That makes one name usable for two kinds of target in one environment:
`Program("smudge")` and `SharedLibrary("smudge")` write `smudge` and
`libsmudge.so`, and compile into directories of their own. The name then
picks out neither, so `get_target("smudge")`, `Default("smudge")` and
`pcons build smudge` refuse it and say why; keep the `Target` the builder
returned, or give one an alias. One name for one kind in one environment is
still refused. In `pcons_metadata.json` each of the two gets an id of
`name#<type>`, so ids stay unique. See `examples/87_one_name_two_kinds`.

**A subdirectory script's paths mean what they say**

A script reached through `add_subdirectory` now reads every relative path
from its own directory, and build-directory paths are absolute, so a script
builds the same standalone and nested. Every example is now also built
nested in the test suite, which is how the fixes below were found.

**Breaking:**

- `project.build_dir` and `env.build_dir` are absolute: this script's build
  directory (`build/<subdir>/` when nested), and `env.build_dir` adds the
  environment's `build_prefix`. `project.build_dir` can no longer be
  assigned. An absolute `target=` is that file exactly, so
  `target=project.build_dir / "x"` no longer picks up a `build_prefix`; write
  `target="x"` or `env.build_dir / "x"`.
- A relative `target=` (or `output=`, or install destination) is taken as
  written: `"build/x"` is a `build` subdirectory of the build directory. A
  leading build-directory component used to be dropped, with a warning for
  hand-typed strings, and a literal `build` subdirectory had to be written
  twice. Write `"x"`, or `env.build_dir / "x"`.
- `$SRCDIR` is the declaring script's directory (was the top-level root).
- `project.node(path)`, a relative `cwd=`, `configure_file()`'s template,
  `write_file()` and a scanner's `scan_deps` read relative paths from the
  script's directory.
- `env.build_relative()` is gone. Put a `Path` in a list-form command and
  pcons writes it from wherever the command runs; a relative one is read
  from the script's directory.
- Running a program the build made: use `tool=` / `$TOOL`, which writes the
  path each shell needs. `./${SOURCES[0]}` failed under `cmd.exe` whenever
  the program sat in a subdirectory.

### Fixed

- In an `add_subdirectory` script: sources and dependencies written
  `project.build_dir / ...` had the subdirectory added twice; Swift module
  paths, installer staging (macOS pkg/dmg, MSIX), Qt deploy bundles, explicit
  moc/uic/rcc outputs, Windows manifests, `.pc` files and graph generators
  called on the subdirectory's project all wrote to the wrong place. The
  default install prefix is one `dist/` for the whole build.

- Two targets no longer share one object file behind your back. A name was
  all that placed a target's objects, so a static and a shared library of
  one name, or one name built in two named environments with no
  `build_prefix`, landed on the same path: one compile ran, with one
  target's flags, and both linked its result. The per-kind directory above
  settles the first case. Where a directory still cannot tell two producers
  apart, pcons now refuses the collision, names both targets and says to
  give each environment a `build_prefix`. (#197)

- `CargoBuild` now tracks a crate's sources through the dep-info file cargo
  writes, instead of a glob taken when the build was described. A module
  added later is rebuilt when it changes, and deleting one no longer fails
  the build until pcons reruns (#173). A generated cbindgen header does the
  same through cbindgen's `--depfile`, which needs cbindgen 0.24 or later.

- `CargoBuild` works in an `add_subdirectory` script. Cargo built into a
  directory other than the one pcons linked from, and the manifest was read
  relative to the wrong directory when the script had no `Project` of its
  own.

- The Makefile generator reads exactly the depfiles the commands write,
  instead of every `*.d` in each output directory, so one named otherwise
  or kept elsewhere is no longer ignored.

- Swift libraries build again with Swift 6, which refuses to emit a
  `.swiftinterface` unless the language mode is stated. Swift compiles now
  always pass `-swift-version`, controlled by `env.swiftc.language_mode`
  (default `"5"`, swiftc's own default on every version). Set it to `"6"`
  for Swift 6 language mode, including strict concurrency checking.

- `create_pkg(welcome=..., readme=..., license=..., conclusion=...,
  background=...)` on macOS now shows those pages in the installer. The files
  were copied into the package's Resources directory, but nothing referenced
  them from `distribution.xml`, so the installer never displayed them.

- `target.depends(alias)` now works correctly; it makes target depend
  on all members of that alias, with their requirements, like a direct
  `depends(target)`. Members added by a later `Alias()` call count
  too.

- An exported `PCONS_BUILD_DIR` that points at another project's build
  directory no longer overwrites that project's build files: `pcons` stops
  and says which project the directory belongs to. An explicit `-B` still
  builds there, with the existing warning. (#190)

- `android_deployment_settings()` now writes into the application's own
  package directory instead of one fixed name under the project's build
  directory. Two applications, two build prefixes, or two
  `add_subdirectory` scripts each get their own file now, instead of
  silently overwriting one another's.

- On Windows, a Qt target whose moc flags changed needed one more `ninja`
  run than it should have to settle. moc writes its depfile target with a
  drive letter, and the automoc tool cut the line at that colon, so moc's
  own output was recorded as an input of the edge that writes it.

- `link(":libfoo.a")` is accepted again. That is the explicit-filename
  form, `-l:libfoo.a` accepted by GNU ld and LLD.  (#176,
  #177)

- Qt builders now work under `add_subdirectory()`. Generated moc, uic and
  rcc files now get written to the proper subdir. (#172)

- An absolute include directory declared in a subdirectory script no longer
  loses its subdirectory, so `-I` points at the headers again. (#179)

- `QtQmlModule` keeps each `qml_files` entry's path in the qmldir and the
  resource alias, so a nested URL like `qrc:/qt/qml/Ui/qml/Main.qml`
  resolves. Two files with one base name in different directories used to
  overwrite each other silently; that is now an error. (#184)

- Two linked Qt targets that both run moc on one header now get an error
  naming the include chain that reached it, instead of a duplicate-symbol
  link failure in generated files. (#185)

- In `build.ninja`, a source file listed as an extra explicit dependency of
  a build step is found through `$topdir` instead of being looked for in the
  build directory. (#210)

- A subdirectory script that creates its own `Environment` no longer
  loses build edges: generators now walk sub-projects' environments too.

- A relative `link_dirs` or `framework_dirs` entry declared in a subdirectory
  script now work, so `-L` (and `-F`) no longer point one level too high.  (#182, following #178)

- `frameworks` and `framework_dirs` on a target's public/private usage
  requirements now get passed to the link line and propagate to dependents, the same
  as `link_libs`/`link_dirs` already did.
  (#182)

- A library search directory set on the environment (`env.link.libdirs`)
  now gets set properly on a link line whenever the target, or something it
  linked, contributes a `link_dirs` entry of its own. The environment's
  directories now follow the target's, the way `env.link.libs` already
  followed usage-requirement libraries.

- `Install`, `InstallAs` and `InstallDir` now anchor their destination the
  way every other builder anchors its targets. A `no_prefix` destination
  written in a subdirectory script lands under that subdirectory's build
  directory, rather than at the top of the build directory, where two
  subdirectories installing to the same relative destination collided; and
  `InstallDir` tells its copy command the directory the stamp names.
  The three builders take an optional `env=` for a destination that has to
  follow an environment's `build_prefix` as well.

### Contributors

- Sylvain Garcia (@Garcia6l20): #172, #177, #179, #181, #183, #184, #185,
  #191 (`env.PyBuilder`) and #193, and raised #170

## [0.29.1] - 2026-09-14

### Changed

- The "build tiers" report (`pcons -v` and `pcons explain`) now lists one
  section per tier, default first, with each section sorted by
  subdirectory and then name. A subdirectory column shows where each
  target lives when the project has any.

### Fixed

- `pcons explain` crashed with an `AttributeError` when a tool or usage
  requirement carried a `(name, value)` define. Those now render as
  `NAME=VALUE`, the way `-D` shows them, and attribute to their preset or
  contributing target like plain defines.

## [0.29.0] - 2026-09-14

This release adds a significant new feature: Scanners. These operate
at runtime, largely replacing the configure-time scans we were using
for C++ and Fortran modules. Those scans were good up to a point, but
there are real-world cases they could not express. Runtime scanners
allow fully dynamic fine-grain multi-phase builds including generated
source files, with proper dependency management throughout. Most of
this now requires the Ninja back-end because Makefiles don't have the
machinery to support this kind of dynamic dependency.

This release also changes which targets are built by default,
introducing the concept of build tiers: what gets built by default
(plain `pcons` or `ninja`), and what goes into `pcons all` or `ninja
all`.

It also includes many other new features and lots of fixes,
including a few unavoidable breaking changes, hopefully minor. Please
read the whole changelog!

### Added

#### Scanners and discovered dependencies

- **Scanners: runtime-discovered dependencies.** A `Scanner` declares
  that some edges' real dependencies, their extra outputs, and even
  parts of their command lines, come from their inputs' *content*. Users can now give
  a command that scans one edge's sources and reports what it found; pcons
  wires a scan edge per governed edge, one collate edge per target, and the
  ninja `dyndep` file that reorders the build. Discovered flags reach a
  command line through a per-edge args file collate writes at a path fixed at
  configure time. Not C++-specific: there's an example at  `examples/70_scene_packs` 
  that packs "scene" files that reference each other by  name. New doc at `docs/scanners.md`.

- **The dependency graphs know about scanners.** `--graph` and `--mermaid`
    no longer draw a scanner's dyndep file as if it were a source: the
    machinery is elided and the edges it governs carry a `scanned: <scanner>`
    line under their name. A new `--graph-detail` asks for more — `scan` draws the
    machinery itself, `discovered` draws what the last build's dyndep files
    actually found, and `headers` draws the compiler's `.d` edges.

#### Multiple environments and cross builds

- **Multiple environments in one project: each can decide where its targets
  are built.** A firmware image and the host tools that build it, or a cross
  build and a host build, can now share one script and even one target name
  without their outputs colliding. 
  - `env.build_prefix` puts everything an environment writes (objects, link
    outputs, `env.Command()` targets) under `build/<prefix>/`. Below that,
    `env.runtime_directory`, `env.library_directory` and
    `env.archive_directory` can be used to place programs, shared libraries and static
    libraries by kind, like the CMake variables. All four dirs are relative to the
    build directory and empty by default.
  - Two targets may share a name when both environments are named and their
    `build_prefix` differs. Where a target is looked up by its string name
    rather than held as a `Target`, the name can carry the environment to
    say which one: `<target>@<env>`, as in `pcons build common@mcu`,
    `project.get_target("common@mcu")`, or the full form `sub::common@mcu`.
  - `add_subdirectory(dir, env=...)` builds an included directory in that
    environment. Include the same directory twice with two environments to
    build it for both; the included script needs no change, since its
    `default_environment` is the one the caller passed.
  - `add_subdirectory(dir, vars={...})` sets the build variables for that subdir's invocation. They shadow the
    command line.
  - `find_package(env=...)` and `add_package_finder(env=...)` search and cache
    per environment, so a cross build and a host build can exist simultaneously.
    See the Changed entry below for what a cross environment now searches.
  - `project.has_target(name)` lists all targets of the given name
  - `env.cross` is the cross preset an environment was retargeted with, or
    None.

  `examples/74_bare_metal` (a firmware image plus host tools) and
  `examples/75_multi_env` show all of this. (#96, #118)

- **A cross build's outputs are named and installed for the platform it
  targets.** New attribute `env.target` is a `Platform` derived from the cross preset's
  triple, or the host when there is no preset. Toolchains consult it, so
  a mingw cross produces `foo.exe` and `foo.dll`, and a cross-built DLL
  installs beside its executable rather than into `lib`. 
  - `android()` takes `stl=` (`"c++_shared"` by default, the NDK's own
    default; also `"c++_static"` and `"none"`).
  - Linking Qt for Android works: its libraries carry the ABI in their names
    (`libQt6Core_arm64-v8a.so`), and `find_qt` now reads that from the
    install.
  - **A Qt application can be packaged as an Android APK.** Three functions
    in `pcons.toolchains.qt`:
    - `android_deployment_settings()` writes the JSON file `androiddeployqt`
      needs: the Qt directories, the host tools, the directories your shared
      libraries landed in, the QML a `QtQmlModule` was built from, plus
      `package_name`, `package_source_dir` (your manifest/Java/resources,
      overlaid on Qt's templates), `permissions` and `build_tools` (the
      newest installed revision by default; `newest_build_tools(sdk)` finds
      it). The file is written once the build description is complete, so
      it doesn't matter where in the script you call it.
    - `android_apk()` stages the application where `androiddeployqt` looks
      for it (without that step the tool reports success having packaged
      nothing), then runs `androiddeployqt` and Gradle from a build edge.
      `no_build=True` does everything but Gradle, which is what CI uses.
      The package is an `all`-tier target, so plain `pcons` doesn't run
      Gradle; `pcons all` or naming it does.
    - `sign_apk()` signs a release package with `apksigner`. The password is
      named, never given: `store_password="env:NAME"` or `"file:PATH"`,
      which `apksigner` reads when the edge runs, so no secret reaches
      `build.ninja`. `pass:` and stdin are refused. The signed package is
      `manual`: it needs a keystore, so it builds only when named.

    The transitive Qt libraries and the QML imports are left to
    `androiddeployqt`, which works them out from the built application. See
    `examples/79_qt_android_apk` and the end of `docs/qt.md`. (#167)
  - `find_qt(probe=...)` picks the discovery method: `"pkg-config"`,
    `"qtpaths"`, or `"auto"` (the default, which tries both). A cross Qt needs
    `probe="qtpaths"`: its `.pc` files describe the target, and only qtpaths
    reports where the host's moc/uic/rcc live. (#127)

#### Commands

- **`env.Command` takes `tool=`: the program that runs the command.** Pass
  the program separately from the inputs, and refer to it as `$TOOL`:
  `env.Command(tool=collate, command="$TOOL $TARGET $SOURCES", ...)`.
  - If `tool=` is a target that this build makes, pcons builds it first (it's
    an implicit dependency, not a source, so `$SOURCES` and `${SOURCES[0]}`
    still mean your inputs), and writes it on the command line the way the
    shell will run it: no more `./` or platform conditionals in the script.
    The target can come from another environment, e.g. a host tool
    processing a cross-compiled file.
  - A `str` or `Path` (`tool="clang-format"`, `tool=Path("/opt/bin/gen")`)
    is treated a program this build doesn't make: found on `$PATH` or at that
    absolute path, with no dependency added. It is not looked up as a target name.
  - In the list form of `command=`, a `Target` or `FileNode` can be an
    element directly, and it becomes a dependency the same way:
    `command=[gen, "$TARGET", "$SOURCES"]` runs the program `gen` builds,
    and `command=[python, "$SRCDIR/tools/pack.py", "$TARGET", packer]`
    passes `packer`'s output as an argument. The first element is the
    program; anywhere else, it's an argument written as its path.

  `examples/77_android_apk` packages and signs an APK with four host SDK
  tools over a cross-compiled library. (#141)

- **`env.Command` takes `depfile=` and `deps_style=`.** A custom command can
  now report the files it turned out to read, the way a compiler does:
  `deps_style="gcc"` for a make-style depfile, `"msvc"` for `/showIncludes`
  output.

- **`env.Command` takes `env_vars=`: environment variables for one command
  alone.** Written into the generated build file (`env NAME=VALUE` on POSIX,
  a new `pcons.util.commands env` helper on Windows), so they survive a
  direct `ninja` run, and no other command sees them — unlike setting `os.environ`
  in the build script, which reaches everything and isn't recommended. `examples/73_command_env`.
  (#109)

- **A `PathToken` file in a command's flags is now a dependency of that
  command.** A `PathToken` in a flag (`-Wl,--version-script=exports.txt`, a
  response file, an options file) is read by the tool, but the command
  previously didn't rerun when the file changed. Now it does, whenever
  pcons knows the file. Include and library directories are unaffected. (#150)

#### Linking and libraries

- **Static libraries may link each other without causing a dependency
  loop.** Two static libraries that call into each other can each
  `link()` the other; that cycle is no longer an error, since neither
  has to be built before the other and every linker can resolve it. On
  Linux the archives reach GNU ld wrapped in `-Wl,--start-group ...
  -Wl,--end-group`; Apple's ld and MSVC's link rescan archives on
  their own and get them as they are. Object libraries and header-only
  libraries may be in such a cycle too. See
  `examples/85_static_lib_cycle`. (#120)

- **`target.set_option("exported_symbols", [...])`**: use this to make a shared library
  or executable export only the named symbols, realized per toolchain as a macOS symbol
  list, a Linux version script, or an MSVC `.def` file. C names, with
  patterns on macOS and Linux. The list is written under the target's build
  directory and the link depends on it. (#149)
- **A `release-fastest` variant**: the compiler's highest optimization level
  that doesn't change results (`-O3`; `/O2 /Ob3` on MSVC), realized per
  toolchain like the other variants. If you want unsafe options like `-ffast-math`, add them explicitly. (#153)

#### Installers and bundles

- **`OverlayDir`: merge several source trees into one directory.** Each
  tree's contents land in the destination keeping their relative paths, the
  later source wins a shared path, and `exclude=` drops globs matched against
  each source root. See `examples/78_overlay_dirs`. (#159)
- **The installer helpers now take `depends=`.** `create_pkg`,
  `create_component_pkg`, `create_dmg` and `create_msix` staged their
  sources with an internally-generated `Install`, so a directory source
  that other targets fill had no way to wait for them. `depends=[...]`
  orders the staging copy after those targets. (#151)
- **`create_macos_bundle` and `create_flat_bundle` take `resources` as a
  mapping** of bundle name to source file, so you can rename bundle
  resources, and `create_macos_bundle` takes `pkginfo` as a `Path` to copy
  in. (#152)

#### Tools and conveniences

- **`env.use_clang_tidy()`**: run clang-tidy alongside every C and C++
  compile, with the compile's own flags. The compile runs either way, so the
  object still appears; clang-tidy's own exit status decides the build, which
  means a warning doesn't fail it and an error does. Pass
  `args=["--warnings-as-errors=*"]` to make warnings fail it too. Composes
  with `use_compiler_cache()`. The driver, `pcons.tools.co_compile`, is a
  launcher; see `examples/76_clang_tidy`.

- **Pcons now prints the variant it's using**: `Generated build files
  for variant debug` on the terminal, or one entry per environment when
  they differ. (#125)
- **`env.clone(name=...)`** names a clone at creation. Named environments
  are how two targets may share a target name. (#147)
- **`get_var()` supports list args.** With a list default, a comma-separated
  value becomes a list: `get_var("PORTS", ["ofx"])` returns `["ofx", "ae"]`
  for `PORTS=ofx,ae`. `type=list` works without a default. (#155)

### Changed

#### Build tiers

- **Restructured which targets build by default, or with `all`.** This release introduces a new concept of "build tiers": `default`, `all` and `manual`. All targets with `build_tier = default` build by default with plain `pcons` or `ninja` or `make` (building all their dependencies as usual); targets with `build_tier = all` build only when individually named or with `all` (e.g. `pcons all`, `ninja all` etc.), and other targets must be named on the cmd line to get built (unless something already getting built depends on them of course).

  - Each builder has a standard setting for whether the type of thing it builds gets into the `default` set: programs, libraries, Commands, documents and bundles go into `default`. Other builders such as installers and archives default to `all`, except test targets (which go into the `test` alias), Qt's `lupdate` and `QtDeploy`, and others with no output files that get set to `manual`. They typically should be invoked explicitly on the cmd line. 
  - To change which tier a given target is in, just set its `target.build_tier`. I.e. to add a zip file to the default build, `zipfile.build_tier = "default"`.
  - To see all targets and what tier they're in, use `pcons explain`, or `pcons -v` to see all the tiers and why each one's in that tier.
  - `Default()` is now rarely needed; when used, it resets the `default` tier to only include the specified targets (as before, multiple calls to `Default()` add default targets). This overrides the standard default tier completely, so the script has complete control of what is built by default. But most of the time, instead of using `Default()`, it'll be easier to include or exclude the desired targets individually by setting their `build_tier`. 
  - `target.build_by_default` is a deprecated alias, kept one release: `True`
    is `"default"`, `False` is `"manual"`, which is what `False` did: out of
    the default build and out of `all`. (#121)

#### Dependencies

- **`depends()` is now the one way to declare a dependency that doesn't go
  on the command line**, and every dependency edge lives in one list with
  the linked libraries, so every part of pcons that walks the dependency
  graph sees the same graph. Several fixes in this release are related to this cleanup
  (#104, #111, #129, #139). What changes for a build script:
  - **Breaking:** `add_dependency()` is gone; write `depends()`. 
  - Each step in a builder decides how tightly it holds a dependency.
    A compile with a depfile becomes order-only: a generated header it
    doesn't include won't recompile it, and neither does a linker
    script. A step with no dependency tracking, such as the link, still
    reruns when the dependency changes. So e.g. `app.depends("app.ld")`
    properly relinks without recompiling when `app.ld` changes.
    See `examples/84_asset_pipeline` for a custom three-step builder
    that shows much of this, including one input a depfile can't see.
    For a file a step reads but never reports (a response file, a
    sanitizer ignore-list), `depends(file, on_change=True)` makes every
    step rerun when it changes (standard implicit dependency); `on_change=False` makes it an order-only dependency.
  - **Breaking:** `depends(..., propagate=False)` is gone. It chose which
    steps a dependency reached; the rule above makes that choice automatic per step.
  - A dependency cycle through `depends()` is reported by the build-order
    check like any other, and `depends()` after `resolve()` raises, like
    creating a target after `resolve()` does (see below).
  - The link line comes from linked targets only, so a `depends()` on a
    target that builds a library no longer puts that library on the link
    line. Link it, or leave it a plain dependency.

- A target created without an environment (`HeaderOnlyLibrary`, the install
  and archive builders) now gets the first environment registered in its
  project, or the nearest enclosing one, rather than the most recently
  registered one. Single-environment projects are unaffected. (#118)

- **Breaking:** a target created after `project.resolve()` is refused. This
  only affects projects that explicitly call `resolve`; most projects
  let pcons do resolution after the project files are read, during the
  generation phase. But if you call `resolve` and then create a new
  target, it would get silently ignored. Now pcons will notify you.

#### C++ and Fortran modules

- **C++20 modules are rebuilt on the Scanner primitive, for clang, GCC and
  MSVC.** Nothing is scanned at configure time any more. Each translation
  unit gets its own scan edge (`clang-scan-deps`, `cl /scanDependencies`,
  GCC's preprocess-only p1689 pass) and each target its own dyndep file; the
  flags that depend on what the scan found — `-x c++-module`,
  `-fmodule-output=`, `-fmodule-file=`, GCC's module mapper, `/interface` vs
  `/internalPartition`, `/reference` — arrive in a modmap written during the
  build. BMIs move to `<build_dir>/cxx_modules/<target>/<key>/`.

- **Generated sources and C++ modules now work together, in both
  directions.** A generated source that imports a module builds, and so does
  a module interface that the build generates: a generated file is just an
  input to its scan edge, so ninja runs the producer first. Neither needs
  staging or a second configure pass. `examples/71_cxx_modules_codegen` and
  `examples/72_cxx_modules_codegen_interface`. (#105)

- **Scanned sources are no longer configure dependencies.** Adding an
  `import` to one file rescans and recompiles that file. pcons doesn't
  re-run, and the neighboring translation units aren't rebuilt.

- **`import std;` is fully dynamic.** Configure describes the standard
  library's module edges but wires nothing to them; the first translation
  unit whose scan reports the import is what builds the BMI and adds the
  object to the link. A project that never imports std builds and links
  nothing extra, and a toolchain with no std module is only an error when
  something actually imports it.

  **Module names resolve through declared dependencies.** A target
  sees the modules exported by the targets it links or depends on. A
  cross-target Fortran `USE` without a `link()` or `depends()` no longer
  orders the build: the dependency carries the exports, the content
  decides the order. The old global scan ordered such a `USE` on its own,
  so a project that relied on that now builds in whatever order ninja
  picks and fails when the provider comes second; the Fortran collate
  warns about a `USE` nothing in reach provides and says which
  dependency to declare.

- **Fortran module scanning moved onto the same primitive**, gaining per-file
  scans, generated-source support, and `restat` — and `--moddir` now follows
  `env.fc.moddir` instead of a hardcoded path.

- **`env.cxx.modules` is now tri-state.** `None` (the default) is auto: an
  extension-tagged module source opts its environment in. `True` also scans
  module units written in `.cpp`/`.cc`. `False` disables scanning for the
  environment, and warns if a module interface would then compile as plain
  C++. `env.cxx.scan_deps` is honored too, overriding which scanner
  executable is used.

- **A scanned build declares `ninja_required_version = 1.11`,** where
  cross-file dyndep references resolve reliably.

#### Paths, environments and cross builds

- **A relative path given to `env.Command`, `Install`, `InstallAs`,
  `InstallDir`, `Tarfile` or `Zipfile` is now anchored at the script that
  declares it**, as it always was for `Program` and `StaticLibrary`. This
  only matters inside a directory reached through `add_subdirectory`:
  - `target="gen.c"` now lands at `build/<subdir>/gen.c`, where it used to
    land at `build/gen.c`.
  - `source="mk.py"` and `depends=["schema.json"]` are now read from
    `<subdir>/`, where they used to be read from the project root.
  - A script that worked around the old behavior by writing the subdirectory
    prefix itself now gets it twice, and should drop it.

  Absolute paths, install destinations, and `$SRCDIR` (still the project
  root) are unaffected. (#137)

- **A cross environment searches its target, not the build machine, in
  `find_package`.** With a cross preset that has a sysroot, the sysroot's
  `pkg-config` files and `usr/include` / `usr/lib` are searched and nothing
  else. With a cross preset and no sysroot, nothing is searched and a lookup
  raises; add a finder for the target with
  `project.add_package_finder(finder, env=...)`. Host environments are
  unchanged. (#118)

- **Breaking:** `Toolchain.get_output_prefix`, `get_output_suffix` and
  `get_install_dir` take an optional target `Platform` as their second
  argument. An out-of-tree toolchain overriding them needs the new
  signature, and should pass the argument through to `super()`. (#127)

- **Breaking:** `android()` requires `api=`; the old default of 21 is gone.
  The API level is the oldest Android release the app runs on, a product
  decision rather than something a build tool should guess. (#127)

- **Breaking:** `HeaderOnlyLibrary(name, env, ...)` takes the environment
  second, like every other builder, and `include_dirs` is now keyword-only. (#124)

#### Installing

- **The Xcode generator's `pbxproj` dependency is now an optional extra.**
  `pbxproj` pulls in `docopt`, which ships no wheel, so every plain
  `pip install pcons` compiled it from source, and failed offline, for one
  macOS-only generator. `pip install pcons` no longer installs it; for
  `-G xcode`, use `pip install 'pcons[xcode]'`. Without it the generator
  says so up front instead of failing partway through.

#### MSVC and Conan

- **The `debug` and `relwithdebinfo` variants compile with `/Z7` on MSVC and
  clang-cl**, not `/Zi`. This is the modern standard.
- **MSVC's C++ compiler gets `/Zc:__cplusplus` by default.** Without it
  cl.exe reports `__cplusplus` as `199711L` whatever `/std:` says (!!).
- **`ConanFinder.sync_profile()` takes its `build_type` from the environment's
  variant** when none is passed: `debug` is `Debug`, the release flavors are
  `Release`, `relwithdebinfo` and `minsizerel` their Conan names. It used to
  default to `Release` whatever the variant. The docs also say how to make a
  conf such as `tools.build:cxxflags` part of Conan's package id. (#156)

### Fixed

#### Dependencies and build order

- **A dependency's generated sources no longer recompile the whole
  dependent.** When a target linked a library whose sources are generated,
  every compile in that target listed the generated files as *implicit*
  deps, so regenerating one recompiled translation units that never touched
  it. They are now order-only (ninja `||`, make's `|`): the file still exists
  before any compile runs, and the depfile decides which sources actually
  included it. (#104)
- **A static library's compiles wait for a dependency's generated headers.**
  Only programs and shared libraries ordered their compiles after the
  non-link outputs of a linked dependency, so a `StaticLibrary` or
  `ObjectLibrary` whose sources included a generated header could compile
  before the header existed. Ordering a compile is a property of compiling,
  not of linking, and now applies to every target type.
- A generator declared with `lib.depends(gen)` now runs before every target
  that links `lib`, not only before `lib` itself. A library whose public
  headers are generated no longer needs each consumer to repeat the
  `depends()`. See `examples/83_generated_public_headers`. (#139)
- `target.depends()` on an install or archive target now orders the build.
  The resolver visits targets in dependency order in a single pass, so a
  target whose sources are other targets has its nodes by the time the edge
  is applied. Before, such edges were silently dropped. Reported in #129.
- `depends(path, propagate=False)` no longer drops the file dependency
  (the flag itself is gone; see Changed).
- `depends()` on an interface target such as `HeaderOnlyLibrary` was
  accepted and silently dropped. The target builds nothing of its own, so
  the ordering now applies to every target that consumes it. (#111, #114)
- A scanner can be attached to a target whose sources are other targets.

- An `ObjectLibrary` used as another target's source no longer makes each
  of its objects an order-only dependency of itself and of every sibling. That was causing erroneous build cycle errors.
- An `ObjectLibrary`'s objects used as another target's sources are no
  longer reported as missing source files on every run. (#145)
- **A custom builder's steps land in the subdirectory that declared the
  target.** Before this, a factory that calls a builder during resolve (the
  `examples/84_asset_pipeline` pattern) ran after `add_subdirectory` had
  returned, so a relative target or source it wrote got created at the top-level
  root rather than into the proper subdir.
- **`InstallDir` sees a file added, removed or renamed anywhere under its
  source tree.** It used to notice only the files that existed at configure
  time, so a new file in a subdirectory was never copied. The copy edge now
  records every directory and file it read in a depfile, and a per-install
  manifest removes files that no longer exist in the source, leaving files
  that other installs put in the same destination alone. (#128, #132)

#### Scanners, modules and Fortran

- **Fortran no longer rebuilds its whole module scope forever.** gfortran
  leaves a `.mod` untouched when a recompile produces an identical one, and
  with that `.mod` as a dyndep output ninja saw the edge as permanently out
  of date — every build after any source edit recompiled everything.
  `restat` on the Fortran compiles fixes it, and gives the right semantics
  for free: a body-only edit recompiles one file, an interface change
  propagates to the module's users.

- **Collate no longer leaves `.sha256` files in the build directory.** The
  dyndep, modmap and exports writers recorded a digest beside each output to
  decide whether it had changed; they compare the file itself now, which also
  repairs an output something else overwrote, and leaves nothing behind for
  `ninja -t clean` to miss.
- **An unresolved `import` of a C++ module now says what is missing.** The
  module collate dropped a logical name that nothing in the scope or its
  dependencies provided, leaving the compiler to say only "module 'X' not
  found". It now warns, naming the compile, the module, and the `link()` or
  `depends()` edge that would carry the providing target's module exports.
  This is just a warning, since a header unit or a module from outside the build
  is legitimate.

- **The Makefile and Xcode generators refuse a project that uses discovered
  dependencies,** with an error naming the edge, instead of writing build
  files that couldn't work. Only ninja can express `dyndep`.

#### Windows, MSVC and Conan

- **Import libraries on Windows are handled automatically in cross builds.** A shared
  library on Windows has an associated `foo.lib`, so now
  a cross build to Windows declares and links it the same way a native build
  does. 
- **clang-cl's `debug` and `relwithdebinfo` variants link with `/DEBUG`**, so
  the build produces a PDB. Only MSVC added the linker flag before; the
  compiled-in debug info went nowhere on clang-cl.
- **MSVC and clang-cl variants select the CRT**: `/MDd` for `debug`, `/MD` for
  the others. Previously cl.exe's default static release CRT was used,
  even with the debug variant's `_DEBUG`, which selects the debug STL.
  The dynamic CRT is also what Conan packages are built against.
- **The Conan profile for clang-cl** now carries the MSVC runtime settings
  (`compiler.runtime`, `runtime_type`, `runtime_version`), no `libcxx`, and
  the conf that makes Conan build with clang-cl and Ninja. 
- Conan packages link in dependents-first order. A listed library now follows every library that uses it, as `pkg-config --libs` orders them. (#157)
#### Installers and bundles

- **`create_macos_bundle()` and `create_flat_bundle()` assemble the bundle
  under the proper build directory**, where `bundle_dir` says.
- `create_macos_bundle()` and `create_flat_bundle()` return a target that
  depends on the bundle's other installs (Info.plist, PkgInfo, resources,
  DLLs), so `Default(bundle)` or `create_pkg(depends=[bundle])` covers the
  whole bundle instead of the plugin binary alone.
- The installer helpers (`create_pkg`, `create_component_pkg`, `create_dmg`,
  `create_msix`) work in an environment with a `build_prefix`: staging and
  outputs now sit under the prefix and the command lines say so. Staging
  is also per environment, so two variants can package the same name. (#143)

#### Environments, variables and the CLI

- **`${TARGET}` and `$TARGET` in a compile or link flag expand to the
  output**, so `link_flags += ["-Wl,-Map=${TARGET}.map"]` puts a map file
  next to the program. `${TARGET}` used to reach the command line as a
  Python repr and `$TARGET` raised "undefined variable". Text attached to
  `$SOURCE`/`$TARGET` in a command with several inputs or outputs repeats
  per path; one such substitution per argument. (#122, thanks @rootsec1)

- A `FlagPair` survives assignment and cloning. Assigning a plain list to a
  flag variable (`env.cc.flags = ["-Wall"]`) keeps it a `FlagList`, and so
  does `env.clone()`, which used to copy each list in a way that dropped the
  grouping. A `FlagPair` appended afterwards still reaches the command line
  as two tokens. (#144)
- `PathToken` accepts a `Path` as well as a string. (#146)
- Two environments could share a name, which left `common@mcu` meaning two
  things. `env.name = ...` after creation now refuses a taken name, as the
  constructor does. (#118)
- `target.public.include_dirs += ["inc"]` (and `+=` on any other usage
  requirement list) silently threw away what it added. Only `+=`
  was affected; `.append()` and `.extend()` always worked. (#108)
- `pcons build VAR=value` accepted the variable and never re-ran the build
  script that reads it, so an already-generated directory kept building
  with the old value. A variable, `--reconfigure` or `--fresh` on
  `pcons build` now forces regeneration; a plain `pcons build` still skips
  the script. (#116)
- A verb in a `cli_group` can now name the targets it needs, with
  `verb.depends(target)`, and `pcons run` builds what every level of the
  command path declared. `pcons run <group>` with only the group's own options no longer
  builds the group's targets and then fails with "Missing command". (#107)
- **Incorrect calls** like `link("/opt/vendor/lib/libfoo.a")` (passing a lib's path to `link`) are now refused by `link()` itself, where the build script can see it, with a message saying what to do. A bare `ws2_32.lib` is still accepted, since that's how MSVC's linker takes an import library. (#123)
- `project.Command()` takes `tool=` too, avoiding the previous "unexpected keyword argument" error. (#141)
- `--graph` and `--mermaid` write their labels with forward slashes on every
  platform. A backslash starts an escape in a DOT label, so a Windows path
  came out mangled.
- A `pragma Singleton` QML file was registered in the qmldir as a plain
  type, so the engine handed out the type instead of the instance. (#118)

### Removed

- **The configure-time C++ module machinery, including the scan cache**
  (`pcons_scan_cache.json`). Scanning is a build edge now, with ninja's own
  dependency tracking, so there is nothing to cache. As with any compile
  edge, upgrading the compiler in place doesn't by itself force a rescan.

### Contributors

- Sylvain Garcia (@Garcia6l20): #107, #108, #116, #118, #127, #137, #138, #139, and the #133 fix
- Abhishek Murthy (@rootsec1): #126
- Alex Smolya (@alexsmolya): #132
- @afonsojanu: #114
- @anisayakmitra-in: docs (#112)

## [0.28.0] - 2026-08-23

### Added

- **`pcons test` builds the test programs first.** Like `ninja test`, whose
  edge already depended on the `test-build` target, `pcons test` now builds
  that target in the directory whose `tests.json` it is about to read, so a
  generated tree with unbuilt binaries no longer reports "Program not
  found", and stale build files regenerate before the tests — or their
  `--list`ing — are read. `--no-build` skips the build step. (#103)

- **New example: custom tools chained into a document pipeline**
  (`examples/69_custom_tools_pipeline`), promoted from the docs tree;
  `docs/pcons-build.py` now builds the documentation site itself.

### Changed

- **Target paths may be written from the project root or the build
  directory.** A leading build-dir component on a `target=` is absorbed,
  once: `build_dir / "out.txt"` and `"out.txt"` mean the same file, in
  every builder. A hand-typed string like `target="build/foo.h"` says so,
  since it may have meant a literal `build` subdirectory of the build
  directory — that must now be written with the prefix doubled
  (`project.build_dir / "build/foo.h"`).
- **`env.Command` now goes through the same builder entry point as every other
  builder,** so target anchoring, source normalization and `depends=`
  happen in one place for all of them. Its output nodes now carry the
  build-dir prefix like a compiler's or a linker's, and objects built from
  a generated source no longer land under a redundant
  `obj.<target>/build/` directory. `Tarfile` and `Zipfile` outputs are
  anchored the same way.
- **Naming a generated file by a bare build-dir-relative path in `sources=`
  is now an error.** Sources name files in the source tree, so
  `sources=["gen/hello.c"]` means the source tree's `gen/hello.c`, not the
  `gen/hello.c` that some target builds. We used to have a workaround for this
  but it caused worse side effects, so this applies the rule uniformly.
  The error names the target whose output it is, and both ways
  to say what was meant:

  ```python
  sources = [gen_hello]  # pass the target itself, or
  sources = [project.build_dir / "gen/hello.c"]  # name the real path
  ```

  **Breaking:** scripts naming generated sources that way must be updated.

  **A dependency cycle is now an error rather than a warning.** The
  cyclic build couldn't work, so an error is better. The error shows
  all the paths in the cycle.

### Fixed

- **Aliases can now contain other aliases.** Cycles are detected and reported.
- **A source or header that gains an `import` now reorders the build on its
  own.** The C++ modules dyndep file was written at configure time out of
  what each translation unit imports, and neither the scanned sources nor
  the headers were configure dependencies, so an added `import` left ninja
  free to compile the importer against a stale BMI — which usually
  compiles, so nothing reported it. Scanned sources are now registered as
  configure dependencies (#100), and the dyndep itself is now regenerated by
  a build-time scan step whose dependencies are the headers the scans read,
  on all three toolchains (GCC's scan already reported them; cl now asks via
  `/sourceDependencies`, clang-scan-deps via a second make-format pass), so
  plain `ninja` picks the change up.
  The scan cache keeps the step cheap — and now serves clang and MSVC
  too, so their reconfigures stop rescanning untouched TUs. The one case
  still needing a `pcons` run is a header newly adding `import std;`
  (only configure can synthesize the std module build); the scan step
  detects it and says so rather than letting the compile fail. (#101)
- **A GCC module interface compile no longer writes a pointless depfile.** 
  The rule deliberately declares no `depfile` — GCC's would name
  the BMI as both target and prerequisite, a ninja dependency cycle — but
  the `-MD -MF` flags stayed in the command, leaving an unread `.d` beside
  every module object. The flags are gone too; header dependencies still
  come from the scan step. (#102)
- **A `Target` passed in `sources=` is now properly compiled.**
  `sources=[gen]` means the files that target builds, the way a path names a
  file.
- **A missing Environment attribute now suggests the real accessor.** The
  AttributeError proposes the closest match (`env.toolchain_name` →
  "Did you mean 'toolchain'?") and lists the environment's properties,
  not just its tools and variables.
- **A `.manifest` or `.def` linker input now works as a source or when generated into build.** Its
  path reached the linker incorrectly; `/MANIFESTINPUT:` and `/DEF:` are now
  rewritten execution-relative like every other path-carrying flag, whether
  the file sits in the source tree or is generated into the build directory
  by `env.Command`.
- **The `lto` preset does proper LTO under clang-cl.** `clang-cl` now realizes `lto` as `-flto`
  bitcode, which lld-link optimizes natively.
- **A discovered doctest or Catch2 case with a comma in its name now
  runs.** Names now get their special characters escaped (doctest: `,`; Catch2: `, [ ] ~ *`
  and backslash). gtest names are C++ identifiers and cannot collide. (#97)
- **`import std;` diagnostics no longer imply the legacy manifest layout is
  the only one supported.** When libc++'s module manifest can't be found,
  the error now lists *both* file names pcons queries
  (`libc++.modules.json` — the modern LLVM ≥ 19 layout used by Arch,
  Debian/Ubuntu and Homebrew — and the older `c++/libc++.modules.json`),
  instead of only the `c++/`-prefixed one. (#98)

### Contributors

- Sylvain Garcia (@Garcia6l20)

## [0.27.0] - 2026-08-18

### Added

- **`pcons explain`** shows how each target's commands are constructed and
  where every piece came from: the concrete command line for every built
  file, the target's effective usage requirements with the target that
  contributed each one (`m  <- math (public)`), the environment each target
  builds with, and each environment's flag provenance attributed to the
  preset, variant or toolchain that set it (`env.explain()`, from the
  command line). Runs the build script but writes no build files. Name
  targets to narrow the report: `pcons explain hello --variant debug`.
  Optional color (`--color`, on by default on a terminal) and command-line
  truncation to the terminal width (`--width`).
- **Commands of your own: `pcons run`.** A build script or an add-on
  module declares commands with `@cli_command()` / `@cli_group()`;
  `pcons run` lists them, `pcons run <name>` runs one with the project
  resolved and the command's own click options. See "Commands of your
  own" in the docs and `examples/65_user_commands`. (#81)
- **A command builds what it needs.** `command.depends(target...)`
  makes `pcons run <name>` write the build files and build those
  targets first — across sibling projects — running the command only if
  the build succeeded. `pcons run` takes `-j` and `--ninja`; a command
  that declares nothing keeps the old behavior: no build files, no
  build. (#95)
- **Tab completion completes nearly everything**: command names, paths
  for the path-taking options, `--debug` subsystems one comma-segment
  at a time, `--variant` values this build directory has used, and
  target names — recorded at generate time, so completion never runs
  the build script. `pcons --help` gains a `Targets:` section from the
  same source. (#91)
- **Defines accept `("NAME", "value")` pairs**, rendering as `NAME=value`
  (a `None` value means the bare name).
- **`project.write_build_files()`: pcons as a library.** A program that
  describes a build in-process gets its build files written immediately —
  no CLI, no deferred generation. Files written this way carry no
  self-regeneration rule unless the driver passes `regen_command=[...]`
  (inferring one from `sys.argv` would name the embedder's program), and
  the "run directly" notice stays silent for a run that generated its
  files. `pcons.cli.run_script()` is the documented entry point for
  custom CLIs. See "Using pcons as a library" in the docs and
  `examples/67_embedded_build`.
- **Multiple top-level projects in one build script.** Each
  `Project()` created outside `add_subdirectory()` is an independent
  sibling with its own build directory, node namespace and build
  files; one `pcons` run generates and builds them all, in script
  order. Targets bind to the project that made them, shared names
  qualified as `project::target`. Multiple siblings may embed the same
  subdirectory (compiled per project), and persisted settings reach
  every project's build directory. The first project gets the
  `-B`/`PCONS_BUILD_DIR` default; later siblings must pass
  `build_dir=`, and two projects claiming one directory is an error.
  See "Multiple projects in one script" in the user guide and
  `examples/66_multi_project`.

### Changed

- **Two targets resolving to one output file is now an error.** Node
  deduplication used to merge them silently: the second target's inputs
  piled onto the first's build edge, so an archive could hold two
  environments' objects with no warning (#96). The error names both
  targets and suggests a distinct `output_name`/`output_prefix` (an
  environment-keyed one when their environments differ) or sibling
  projects.
- **The CLI is driven by now [click](https://click.palletsprojects.com/).** Improved help output
  and error messages now: commands get their own section, each option
  prints its metavar once, and `-C/--directory` is listed rather than mentioned only
  in prose. `pcons -- generate` runs `generate` instead of failing, and abbreviated
  long options (`pcons --verbo`) are no longer silently accepted. click is now a
  runtime dependency.
- **`--` always means targets follow.** `pcons -- clean` builds a target
  named `clean`; it used to run the `clean` command (deleting the build
  directory), while `pcons FOO=bar -- clean` built the target — the two now
  agree. To run a command, name it before any `--`.
- **`--pdb` (or `PCONS_PDB=1`) opens pdb postmortem when a build script
  crashes**, at the raise site in the script, after the normal error report.
- **`pcons cache` is a group of `list`, `show`, `clear` and `path`.** `pcons cache
  --help` describes each one; bare `pcons cache` still lists.
- **C++ module scanning is cached.** Configure re-scans a source only
  when it or its flags changed, cutting configure time on module-heavy
  projects. (#83)
- **Toolchains load only when used.** `import pcons` drops from 66 ms to 41 ms:
  toolchain modules import on first lookup, so a C build no longer pays for Qt,
  CUDA, Swift and the rest. `from pcons.toolchains import GccToolchain` and
  name-based lookup (`Environment(toolchain="gcc")`) work unchanged.

### Fixed

- **A bare `Configure()` caches in the run's build directory.** It defaulted
  to a literal `build/`, so `pcons -B out` wrote `pcons_config.json` to a
  directory the build never used. It now honors `PCONS_BUILD_DIR` like
  `Project` does; passing `build_dir=` explicitly is unchanged.
- **`raise SystemExit("message")` from a build script prints the message.**
  The CLI now properly prints the message on stderr, as it does when
  the script runs directly under python. Also `sys.exit(0)` now generates build
  files before exiting, matching a direct run.
- **Empty command arguments survive ninja generation.** An empty token
  (`"--flag", ""`) was dropped from the command line; it is now quoted so the
  program receives an empty string.
- **`$SRCDIR` expands correctly inside path flags.** `-I$SRCDIR/dir` now 
  correctly produces `-I../../dir` from a two-level build directory.
- **Include paths under the build directory render build-relative.**
  `-Ibuild/gen` doesn't get mangled.
- **`env.cxx.set_standard()` applies the standard flags once in multi-toolchain
  environments.** even with toolchains sharing the cxx tool (Swift + LLVM in
  C++-interop builds).
- **`--graph` and `--mermaid` write the graph.** : Regression fixed.
- **`pcons generate --mermaid > deps.mmd` produces a file Mermaid accepts.** The
  `# Mermaid dependency graph` label above it was a DOT comment, not a Mermaid one.
  Dropped for both formats; stdout now carries the diagram and nothing else.
- **A bare `pcons <target>` with no `pcons-build.py` says so**, instead of reporting
  the missing build files that followed from it. `pcons build <target>` is unchanged
  and still drives whatever build files are there.

### Contributors

- Sylvain Garcia (@Garcia6l20)

## [0.26.0] - 2026-08-08

This release is mostly about the edit-build loop: `pcons --watch` rebuilds as you
type, and commands can now run behind a launcher or inside a persistent worker
when starting a tool costs more than running it. Build scripts get typed
`get_var()` and a per-build-directory cache, so a setting you chose once stays
chosen.

### Added

- **`--watch`: rebuild as you edit.** `pcons --watch` (or `pcons build --watch`)
  builds, then rebuilds whenever anything in the source tree changes, until you
  press Ctrl-C. Editing the build script counts, so a new source file or a
  changed flag takes effect without restarting, and a failed build leaves the
  watch running. Nothing the build itself writes is watched, including outputs
  that land outside the build directory, so a generator writing beside its
  sources does not retrigger itself. Native filesystem notification comes from
  `watchfiles`, which now installs with pcons on Linux, macOS and Windows;
  elsewhere, `pip install 'pcons[watch]'`.
- **A watch says when a build did not converge.** A command that never creates
  the output it declares leaves ninja rerunning it on every build, silently and
  successfully. `--watch` now asks ninja whether work remains and passes on its
  answer, naming the output; and if the watch ends up feeding itself, it stops
  and names the file responsible rather than spinning.
- **`get_var()` converts to the type its default implies.** It always returned a
  string, so every project invented its own truth table for boolean options and
  they disagreed: `get_var("USE_CUDA", "0") == "1"` silently ignores `USE_CUDA=ON`,
  and the user who typed the CMake spelling gets the flag dropped with no warning
  at all. Pass a typed
  default instead -- `get_var("USE_CUDA", False)`, `get_var("OPT_LEVEL", 2)`,
  `get_var("PREFIX", Path("/usr/local"))` -- or `type=bool` where there is no
  default. Booleans take `1/on/yes/true/y` and their opposites, case-insensitively;
  a value that doesn't parse is an error naming the variable. With neither a
  default nor a `type=`, `get_var()` returns the raw string as before. (PR #66)
- **Settings chosen on the command line persist per build directory.** `pcons
  VAR=x` followed by a bare `pcons` used to lose `x`. Build variables, the variant
  and the generator are now remembered in the build directory, like CMake's cache.
  The current command line still wins, then the environment, then the cache; only a
  successful run writes, and only the values it was given, so neither a failed
  configure nor a bare run can clobber what's there. `pcons cache
  list|show|clear|path` inspects it, `--fresh` discards it first, and `get_cache()`
  gives a build script the same store for its own data. (PR #64)
- **Command launchers**: run a tool behind another program.
  `env.cc.launcher = ["ccache"]`, or `env.Command(..., launcher=[...])` for one
  edge; they stack, outermost first. `compile_commands.json` still reports the
  compiler rather than whatever is wrapping it. See
  `examples/63_command_launcher` and the user guide.
- **Persistent workers**, for actions that cost more to start than to run.
  `env.Command(..., worker=Worker(command=[...]))` routes an action through a
  process that has already paid that cost, and forks a pristine child per
  action so nothing one leaks into the next. pcons defines what a worker must
  do (`docs/worker-protocol.md`) rather than implementing one, so a project can
  bring any kind; `PythonWorker(preload=[...], setup=...)` is bundled for
  Python actions. Workers start on demand and exit when idle, and a build that
  cannot reach one runs its commands directly. `PCONS_WORKER_DEBUG=1` says why
  a worker was not used. See `examples/64_persistent_worker`.

### Fixed

- **`env.use_compiler_cache()` produced a build that could not run.** It
  prepended the cache to the compiler as a string, so the two became one shell
  word and every compile failed with `ccache /usr/bin/cc: No such file or
  directory`. It sets a launcher now. The old tests asserted on the command
  string and skipped entirely unless a cache was installed, so this was
  invisible.
- **A command that writes `$SOURCE` where several sources will land now
  warns.** Both spellings mean every source, but only the plural says so; in
  the singular the extras reach the command as arguments it never asked for.
  `project.Command`'s documentation had this backwards. Use `$SOURCES` when
  that is the intent, or `${SOURCES[0]}` to name only the first.
- **Diagnostics name the build script, whichever entry point was used.**
  Source locations were captured a fixed number of frames up, so the same
  mistake was reported against `pcons/core/project.py` when written one way
  and against the build script when written the other.
- **`project.Command` accepts what it documents.** Its typing stub is
  generated from the registered builder, which had never gained `restat`,
  `write_if_different` or `cwd`; a test now compares the two signatures.
- **Repeated `-Xlinker` directives keep their arguments.** Two `-Xlinker -rpath
  -Xlinker <path>` directives collapsed into one: the repeated `-Xlinker -rpath` was
  dropped as a duplicate, leaving the second path with no directive in front of it and
  the linker reading it as a stray argument. Consecutive pass-through flags are now
  one unit, so a whole directive is compared as a whole. Same fix for clang-cl's
  `-Xclang`.
- **Non-ASCII filenames work on Windows.** Generated build files were written in the
  locale's encoding, so on Windows a project with, say, a Japanese filename failed to
  generate at all, and an accented one produced a build file ninja misread -- it reads
  them as UTF-8. Build files, `compile_commands.json`, dependency files, generated
  `.pc` files and the configure cache are now written as UTF-8 everywhere.
- **A `$` in a filename no longer breaks the whole build.** `Command()` sources and
  targets are written to per-edge ninja variables, and those values were not escaped:
  one dollar in a filename and ninja rejected `build.ninja` outright with "bad
  $-escape", so nothing built at all.
- **A space in a path no longer breaks the Makefile generator.** It escaped `$` and
  nothing else, so make read `obj.my_program/src with spaces/my program.c.o` as three
  targets and stopped with "No rule to make target". Targets, prerequisites,
  order-only prerequisites and include lines now escape spaces too.
- **Paths with spaces reach the compiler intact on Windows.** A token containing
  `$out` was quoted by pcons and then again by ninja, so clang-cl got
  `"/Fo"obj.my_program/my program.c.obj""` and read it as four arguments. ninja
  escapes `$in` and `$out` for the platform it runs on, so pcons leaves those tokens
  alone; `$topdir` and the rest are still quoted here, since ninja expands them
  verbatim. `examples/10_paths_with_spaces` now runs on every platform, under both
  ninja and make.
- **A command argument starting with `#` is now quoted.** Unquoted, `/bin/sh` read it
  as a comment and silently discarded it *and every argument after it* -- the command
  ran, and did something other than what the build script said.
- **Repeated flag merges no longer grow the flag list.** A usage requirement that
  reached a target by more than one dependency path could be appended again on each
  merge: once for a `FlagPair` whose flag the toolchain doesn't list as taking a
  separate argument (`FlagPair("-custom", "value")`), and once for a separated-argument
  flag that had been written out ungrouped. Found by the new property tests.

### Contributors

- Sylvain Garcia (@Garcia6l20)

## [0.25.0] - 2026-08-05

This release turns a class of silent mistakes into errors. Several things that
pcons used to accept and quietly ignore now raise, so a build script that has
been carrying a typo will stop rather than keep building the wrong thing --
see **Changed** below for each one and what to write instead.

### Added

- **Staged generation** for projects whose target list is decided by data the build
  itself produces (a definition language, an IDL, a plugin manifest). A configure
  dependency may be a build output, so the build tool produces it, re-runs pcons, and
  reloads. `project.generated_input(path)` returns the path or `None`, and
  `@project.when_generated(path)` runs a block only once it exists; both register the
  path so the re-run happens automatically. Waiting on a file no rule produces is an
  error. See `examples/57_staged_generation`.
- **`env.Command(..., write_if_different=True)`** restores any output a generator
  rewrote with identical content, timestamp included, and implies `restat`. Without it,
  `restat` buys nothing from the many generators that rewrite everything every run — one
  changed input rebuilds the world.
- **Generated build files re-run pcons on their own.** `build.ninja` now carries a
  `generator = 1` edge (and the Makefile a remake rule) listing the build script, every
  Python module imported from inside the project tree, `configure_file()` templates, and
  anything added with the new `project.add_configure_dependency(path)`. Editing any of
  them re-runs pcons before the build proceeds, in the same `ninja` invocation — no
  wrapper script, no silently stale graph.
- **System include directories.** `env.cc.system_includes` / `env.cxx.system_includes`
  and `target.public.system_include_dirs` emit `-isystem` (GCC/Clang), `/external:I`
  plus `/external:W0` (MSVC), or `-imsvc` (clang-cl), so vendored third-party headers
  can be found without their warnings breaking a `-Werror` build. They propagate,
  deduplicate, and relativize like ordinary include dirs. See
  `examples/58_system_includes`.
- **`env.Command(..., cwd=...)`** runs a command somewhere other than the build
  directory — the source root, typically, for a generator that opens an input by a path
  relative to it. There was no way to say this, and the obvious workaround (`cd $SRCDIR
  &&` inside the command) is a trap: it strands everything pcons wraps around the
  command. `$SOURCE`, `$TARGET` and `$SRCDIR` come out relative to the directory named,
  the paths stay relative so `build.ninja` is still relocatable, and the command is
  returned to the build directory afterwards. A relative `cwd` is taken from the project
  root. Ninja and Make both. See `examples/60_command_cwd`.
- **`target.pre_build(command)`**, the mirror of `post_build()`.
- **`depends=` on the compile builders** (`Program`, `StaticLibrary`, `SharedLibrary`,
  `ObjectLibrary`, and `env.<tool>.Object()`), matching `env.Command(depends=...)`. A
  generated header can now be ordered before the object that includes it without a
  coarser target-level dependency.
- **`Node.add_inputs()`** for positional inputs — the files an edge's command consumes.
  Builders use it to keep the input list in step with `build_info["sources"]`.
- **`env.<tool>.Object("foo.c")`** — the one-argument form, deriving the object path,
  instead of `TypeError: argument should be a str or an os.PathLike object`. Whether a
  lone argument is the target or the source is decided by the builder's *target*
  suffixes, so compiling a file the builder doesn't advertise (a `.cu` as C++) works,
  which is the point of the explicit form.
- **`project.MetalLibrary(name, env, sources=["a.metal", ...])`** is the whole Metal
  pipeline in one target: each shader compiles to an `.air`, and the `.air` files link
  into the `.metallib` an application loads. It returns a `Target`, so a metallib can be
  a default target, an alias member, or something to `Install` — `env.metal.Library`
  returns nodes, like every tool-namespace builder, which left a metallib unable to be a
  build target at all. The output is named verbatim (no `lib` prefix), since shaders are
  looked up by name at runtime. See `examples/62_metal_library`.
  **`env.metal.Library`** links `.air` files into a `.metallib`
  (`xcrun metallib`), so the Metal pipeline now produces the full
  application-loadable form. It has its own `libflags` var, since the
  compile flags (`-I`, `-std=metal3.0`) aren't accepted by `metallib`.
- **`${SOURCES[n:m]}` slices** in `env.Command`, with either end optional, for the common
  shape where the number of inputs is a property of the project rather than of the rule:
  `command="./${SOURCES[0]} $TARGET ${SOURCES[1:]}"`. Anything else inside `${...}` now
  raises — an unrecognized form previously reached `build.ninja` as a shell-escaped
  literal and ran as nonsense, which is the opposite of pcons's fail-fast rule.
- **A substitution can be part of an argument** rather than having to be all of one:
  `./${SOURCES[0]}`, `--out=$TARGET`, `$TARGET.tmp`. It previously had to be a whole
  whitespace-separated word, which ruled out the one spelling that actually runs a tool
  the build just produced — a bare `${SOURCES[0]}` expands to a build-directory name
  like `collate`, and a POSIX shell looks a bare name up on `$PATH`, where it is not
  (`examples/57_staged_generation` and `59_codegen_sources` were relying on the current
  directory being on `$PATH`, and now say `./`). Text attached to a form that expands to
  several paths repeats on each of them, so `-i${SOURCES[1:]}` is `-ione.def -itwo.def`.
  See `examples/61_command_substitution`.
- **`ToolChecks.check_define()` reads macros out of project headers**, via `headers=`,
  `include_dirs=`, and `defines=` — matching `check_type()`/`check_function()`, which
  always took `headers=`. Previously it preprocessed an empty source and so could only
  report compiler builtins. New `check_defines(names, ...)` answers many macros in a
  single preprocessor run, which matters because configure time is dominated by process
  startup. Undefined, defined-but-empty, numeric, and string-valued macros are all
  distinguishable in the result; quotes are retained.
- **`check_define(..., as_string=True)`** (and the batch form) returns the string a macro
  denotes rather than its expansion text: adjacent literals concatenated, quotes removed,
  simple C escapes decoded. `#define DIR "/opt/" "app"` reads back as `/opt/app` instead
  of the seven characters `"/opt/" "app"`. Raises if the macro isn't a string literal.
- **Per-file flags without a second target.** `target.add_sources([...], env=other_env)`
  (and `add_source`) compiles those sources with a different environment while they stay
  part of the target — so they keep its include dirs, defines, and everything inherited
  from its dependencies. Previously the only route was a second one-file target, which
  starts from nothing and has to re-state all of it. `examples/17_object_sources` shows
  this alongside `env.cc.Object()`, which remains the tool for sharing one compiled
  object between targets.
- **`Toolchain.source_suffixes()`** enumerates the extensions a toolchain compiles, for
  diagnostics. It probes `get_source_handler()`, so it can under-report but never lie.

### Changed

- **An unknown usage-requirement name raises.** `target.private.lib_dirs.append(...)` was
  accepted, stored, and never read — the lists are consumed by name, so the real field
  (`link_dirs`) stayed empty and the build failed later with `ld: library 'Foo' not
  found`, naming the library rather than the typo. Unknown names now raise with a
  suggestion (`Did you mean 'link_dirs'?`) and the list of known names. Toolchains that
  consume their own names declare them with `register_usage_requirement()`; the type
  stubs and the runtime set are now the same list, checked by a test.
- **An unknown tool variable raises when assigned.** `env.cxx.cxxflags = ["-O2"]` was
  stored under the wrong name, read by nothing, and left the build unflagged — reading it
  back already raised, but writing it didn't. Assignment now only updates variables the
  tool declared, with a suggestion (`Did you mean 'cxx.flags'?`) and the list of real
  ones; `env.<tool>.set(name, value)` introduces a genuinely new variable. Namespaces
  nobody declared (a bare `env.add_tool("x")`) stay open — with no known-names list there
  is nothing to check against.
- **`target.set_option()` takes only declared options.** A misspelled key was stored and
  never read; `set_option("install_names", ...)` silently left the library's install name
  at its default. Options are declared by whatever consumes them —
  `register_target_option()`, called from the toolchain, not core — and the error lists
  each one with what it does.
- **A source added to a target twice raises.** Object nodes are shared, so the file
  compiled once but was consumed twice, and the linker reported duplicate symbols naming
  a single object file — which reads like a linker bug rather than a build-description
  mistake. Passing `env=` is the exception: on a source the target already has it sets
  that source's environment in place, so per-file flags need no hole cut in a globbed
  source list.
- **`Node.depends()` now adds an *implicit* dependency**, not a positional input — the
  same meaning `Target.depends()` and `env.Command(depends=...)` already had. It used to
  land in `$in`, so ordering a generated header before an object gave the compiler two
  inputs and `cannot specify -o when generating multiple output files`. Builders that
  need the old behavior use the new `Node.add_inputs()`.
- **Builders reject unknown keyword arguments** instead of silently ignoring them.
- **`env.metal.MetalObject` is now `env.metal.Object`.** The tool namespace already says
  "metal", so the prefix was redundant — and `env.metal.Object`, the natural spelling,
  used to fail with "Tool 'metal' has no variable 'Object'". No alias is kept.
- **`env.override()` keyword arguments no longer accept lists** — `override(cxx__flags=
  ["-O1"])` raises with a message naming the flags it would have discarded and showing
  each alternative. The keyword form assigns, but at a call site it reads as "add", and
  assigning silently dropped everything the environment already carried. Which of add /
  remove / reorder / replace was meant can't be inferred, so it's spelled out in the
  block, where a flag list is an ordinary Python list:
  `with env.override() as e: e.cxx.flags.append("-O1")`. Keyword arguments remain the
  shorthand for scalars (`variant="debug"`, `cc__cmd="clang"`).
- **Install target names derive from the whole destination path**, so they are unique by
  construction: `install_MyPlugin.bundle_Contents_MacOS` rather than `install_MacOS`
  renamed 278 times. Shallow destinations are unchanged (`install_bin`, `install_dist`).
  The dedup warning remains for genuine collisions.

### Fixed

- **Regeneration no longer produces a *different* manifest.** pcons ran the build script
  with `__file__` set to however the script was named, and its own regen edge names it
  relatively (`-b pcons-build.py`) — so `root = Path(__file__).parent`, the first line of
  most build scripts, was the project root on a user's run and `.` on a regenerated one.
  Every path derived from it changed spelling, and a build that had worked for weeks broke
  the first time staged generation forced a regen mid-build, with nothing to see.
  `__file__` is now absolute, as CPython makes it for a script (3.9+). A round-trip test
  generates a manifest both ways and asserts they match.
- **`write_file(path, content)`** writes a file the build script computes — an Info.plist,
  a PkgInfo, a generated header — at configure time, if the content differs. It costs no
  rule and no process, keeps the content out of the build file, and has no quoting to get
  wrong; unchanged content keeps its timestamp so nothing downstream rebuilds. Pass
  `bytes` when the exact bytes matter. Relative paths are taken from the project root,
  like every other path in pcons.
- **`create_macos_bundle(pkginfo=...)`**, and a string `info_plist=` is now written at
  configure time rather than through a `python -c` command per bundle. Ten bundles go from
  23 rules to 13 and from 18.9 KB of manifest to 6.3 KB, with no plist text left in the
  build file. For a template with placeholders, substitute it first and pass the result:
  `info_plist=configure_file(tmpl, out, subs)`.
- **A `configure_file()` template re-runs pcons when it changes.** The substitution happens
  at configure time and nothing in the generated build knows the template exists, so
  editing `config.h.in` left the generated header stale and every compile kept using it,
  with nothing to see. The template is now a configure dependency, like the build script.
- **Windows manifests: `dpi_aware="PerMonitorV2"` produced an executable that would
  not start.** `dpiAwareness` was emitted under the 2017 WindowsSettings namespace, where
  `gdiScaling` lives; it belongs to 2016. Windows responds to an unrecognized setting by
  refusing to build an activation context at all, so the process died at load with "the
  side-by-side configuration is incorrect". The XML looked right, which is why no test
  caught it — `examples/20_windows_manifest` now links and *runs* a private assembly.
- **Windows manifests: an app and its assembly disagreed about the architecture.**
  `create_assembly_manifest()` mapped `x64` to the `amd64` a manifest requires;
  `create_app_manifest()` wrote `x64` through verbatim. Windows matches
  `processorArchitecture` literally, so the dependency never bound. An unmappable
  architecture now raises instead of reaching the manifest, and `create_app_manifest()`
  takes an explicit `arch=` like its counterpart.
- **Conan: macOS's `gcc` is reported as `apple-clang`.** `/usr/bin/gcc` on macOS is a
  shim for Apple Clang, so a toolchain named `gcc` was described to Conan as GCC and
  given Apple Clang's version number. That worked only while the two numbering schemes
  overlapped; Apple Clang 17 left GCC's range behind, and the build stopped with
  `Invalid setting '21' is not a valid 'settings.compiler.version' value`. The compiler
  is now asked what it is, so a real Homebrew `gcc-14` is still reported as GCC.
- **A path flag spelled with `=` is no longer mangled.** `--sysroot=/opt/wasi-sdk` was
  split on the flag name alone, leaving `=/opt/wasi-sdk` — which does not look absolute,
  so it was rewritten relative to the build directory and reached the compiler as
  `--sysroot../=/opt/wasi-sdk`.
- **`configure_file()` and `write_file()` read and write UTF-8**, not the locale's
  encoding — a build file has to come out the same on every machine, and cp1252 would
  refuse a plist containing `©` or make the write-if-changed comparison mismatch on every
  run.
- **An in-tree virtualenv is no longer a configure dependency.** `uv venv` puts one at
  `.venv` by default, under the project root, so every installed module joined the regen
  edge and upgrading any dependency re-ran pcons. Found by `pyvenv.cfg` rather than by
  name.
- **A hand-written `-Wl,-soname` / `-Wl,-install_name` suppresses the automatic one** in
  every spelling the linker takes (`,`, `=`, and the `-Xlinker` long form), and whether it
  sits in a target's `link_flags` or in `env.link.flags`. The automatic flag is appended
  after, and `ld` takes the last one, so a missed spelling silently overrode the project's.
- **`InstallDir()` merges instead of deleting its destination.** It ran `shutil.rmtree`
  before copying, so installing into a shared directory — a plugin's config directory, a
  system prefix — silently took everyone else's files with it, and the docstring said only
  "recursively copies an entire directory tree". It now leaves files it didn't put there,
  and skips files already identical, so one touched asset no longer rewrites the whole
  tree. `replace=True` on `pcons.util.commands.copytree` restores the clearing behaviour.
- **`Install(..., mode=0o755)`** sets the installed copy's permissions. `copy2` carries the
  source's across, which is usually right; this is for a file that has to arrive more
  permissive than it sits in the tree — a script checked in 0644 that must be executable.
  Installs sharing a mode share a rule.
- **Installing several files into one directory no longer warns.** The auto-generated
  target name derives from the destination alone, so those names collide by design and all
  but the first were renamed with a warning — 18 of them per configure in one real project.
  A warning that fires on correct, ordinary usage teaches people to ignore warnings. Only a
  repeated explicit `name=` warns now.
- **A command naming a path under the build directory warns.** `project.build_dir` is
  relative to the project root while a command runs *in* the build directory, so
  `f"-Wl,{project.build_dir}/libfoo.dylib"` resolves to `build/build/...` — and a tool that
  only reads the path finds nothing and carries on. An edge with `cwd=` is left alone,
  where the frame is explicit; `PCONS_WARN_BUILD_DIR_PATHS=0` silences it for the rare
  path that is right as written.
- **An `env.Command` target outside the build directory lands there.** A node path is
  stored relative to the project root, so a destination named by absolute path — a staging
  tree, an install root — arrived at the generator indistinguishable from an ordinary
  build output and was written into `build/` instead. Exit 0, no warning, and the rebuild
  was clean because ninja tracked the path it had written: the build was self-consistently
  wrong. `env.Command` now records where the output really lives, the way `Install()`
  already did, and the two agree.
- **Per-node command variables no longer fork a rule each.** A toolchain's
  `_build_info["vars"]` — a Swift module's name, a Qt resource's name, a QML module's
  URI — was substituted into the command text before the generators saw it, so every
  module and every resource got a private copy of its rule. The reference now survives to
  the generator: ninja writes the value on the build statement and shares one rule, while
  make and `compile_commands.json`, which have no per-edge variables, substitute it as
  before. Six `.qrc` resources produce one `rcc` rule instead of six. A variable that
  would shadow `$in`/`$out`/`$topdir`/`$source_N`/`$target_N`/`$out_basename` raises
  rather than silently displacing the edge's own paths.
- **Shared libraries share one link rule.** The automatic `install_name` (macOS) and
  `SONAME` (Linux) had the library's own filename formatted into the flag, and a ninja
  rule is identified by its command text — so every shared library got a private copy of
  the whole link rule. Twenty libraries now produce one rule instead of twenty. The flag
  is a `TargetPath(basename=True)` marker, which the generators render through a per-edge
  variable. An explicit `set_option("install_name", ...)` still takes a rule of its own,
  which is what asking for a specific name means, and a hand-written
  `-Wl,-install_name,`/`-Wl,-soname,` in `link_flags` now suppresses the automatic one
  (that is what `get_link_flags_for_target`'s `existing_flags` argument was always for).
- **Identical `env.Command` commands share one ninja rule.** Each edge was pinned to a
  rule named for a fresh uuid, which bypassed rule deduplication entirely and made every
  run write a different `build.ninja`. 200 identical commands now produce one rule
  instead of 200, a third less manifest text, and the same bytes on every run —
  reproducible manifests are also easier to diff and to read. Pass `rule_name=` to
  `GenericCommandBuilder` to pin an edge to a rule of its own.
- **A command token that starts with a quote raises** instead of reaching the program with
  the quotes attached. `command=f'"{tool}" $SOURCE'` is the reflex from every other build
  system, and pcons already quotes each token for the shell it writes for, so the failure
  was `/bin/sh: "/Applications/.../Rez": No such file or directory` — the quoted string
  named as if it were a filename. Only a *leading* quote counts: `-DNAME="value"` wants
  its quotes delivered. Tokens carrying shell syntax of their own are left alone, and
  `Verbatim("...")` says the quotes are meant.
- **`$$` in a command no longer produces an unparseable ninja file.** The escape was
  applied twice — `cd $$OLDPWD` came out as `cd "$\$$OLDPWD"` — and ninja rejected the
  whole manifest with "bad $-escape", so nothing built at all. `$$` now collapses to one
  literal dollar during substitution, the single place every other template goes through,
  and the generator escapes it once. As documented, that dollar reaches the command
  verbatim rather than being expanded by the shell (which is what `-Wl,-rpath,$$ORIGIN`
  and `awk '{print $$1}'` need); read environment variables in the build script with
  `os.environ` instead.
- **`env.Command()` expands the environment's variables in its command.** `$MYVAR` was
  validated and then thrown away, so the reference reached `build.ninja` intact and ninja
  expanded it to nothing. A list-valued variable becomes one argument per element.
- **A `$name` that is not a variable the generator defines is no longer written bare into
  `build.ninja`**, where ninja expanded it to the empty string — `cd $OLDPWD` became
  `cd`. Only `$in`, `$out`, `$topdir` and the per-edge `$source_N`/`$target_N` are
  variables; everything else is a literal dollar and is escaped as one.
- **`pre_build()` / `post_build()` no longer run on the target's object files.** The guard
  accepted `node in target.nodes`, which is intermediates *plus* outputs, so a step meant
  for a linked library was appended to every compile rule the target owned —
  `install_name_tool -id ... $out` on a `.o` fails outright ("changing install names or
  rpaths can't be redone"). It only stayed harmless while the target compiled nothing of
  its own, so `SharedLibrary(sources=[objlib, "x.c"])` with a post-build step broke. Now
  the test is `output_nodes` alone; an ObjectLibrary's objects are its outputs, so they
  still qualify. Both generators.
- **`write_if_different` no longer switches itself off in silence.** It wraps the
  command as `stash --pre $out && <your command> && stash --post $out`, and both halves
  name their files relative to the directory the build system started them in. A `cd`
  inside the command left `--post` in the wrong place: it found none of the outputs it
  had stashed, restored nothing, and exited 0 — so `restat` quietly stopped suppressing
  anything and a byte-identical generated file relinked a 15 MB library on every build,
  with nothing in the output pointing at the cause. `--pre` now records the run, and
  `--post` fails with an explanation when it can't find that record. Use the new
  `env.Command(cwd=...)`, which changes back.
- **An unrecognized source extension is an error, not a target.** `sources=["k.cu"]` with
  a toolchain that has no `.cu` handler emitted no compile rule and made the *source file*
  a default target, so ninja reported `'k.cu' missing and no known rule to make it` about a
  file sitting in the source tree. It now raises at configure time, naming the extension,
  the extensions each toolchain does handle, and the escape hatch (`env.cxx.Object(...)`).
  A known extension whose tool is absent from the environment raises too, with its own
  message — it previously logged a warning and then produced the same broken build.
- **Dot and Mermaid graphs show implicit dependencies.** `generators/graph.py` walked only
  positional inputs, so scanner- and depfile-discovered edges were invisible.
- **Shell operators survive into Makefile recipes.** Every metacharacter was quoted for
  the bash-style recipe, so a command written `tool $SOURCE > $TARGET` emitted
  `tool src '>' out` — the tool received ">" and the output path as arguments and nothing
  was redirected. Pipelines and `&&` chains had the same problem. The ninja generator
  already exempted operators; that knowledge now lives in one place and applies to every
  shell.
- **Configure checks compile the way the build does.** `env.<tool>.defines` and
  `.includes` were never applied to any probe — only `flags` were — so `check_header()`
  couldn't find a header on the project's own include path, and a macro read out of a
  header that takes a different `#ifdef` branch came back with a plausible **wrong value**
  rather than an error. Per-call `defines=` adds to the environment's rather than
  replacing them. Cached answers computed without them invalidate themselves, so expect
  one slower configure after upgrading.
- **`env.Command` preserves the order sources were declared in.** Target sources were
  appended after path sources regardless of where they appeared, so
  `source=[built_tool, *data_files]` made `${SOURCES[0]}` a data file and the build tried
  to execute it. `$in` order was wrong too, which matters to anything order-sensitive.
- **Object files are keyed by environment, so multi-architecture builds are correct.**
  Two targets compiling one source with different environments shared a single object
  file: a universal build compiled `-arch arm64` once and linked those objects into the
  x86_64 binary too. Effective requirements deliberately exclude `env.<tool>.flags`, so
  the architecture — or any other per-target flag — was invisible to object identity.
  Sharing between targets that genuinely use the same environment is unaffected.
- **`create_universal_binary()` no longer needs a manual `project.resolve()`.** It read
  `output_nodes` eagerly, which are empty until the resolve phase, so the documented
  example raised "requires at least one input". Targets are now passed through to the
  command and resolved with everything else. Its docstring example works as written.
- **Install-heavy projects generate in linear time.** `Project.get_child_nodes()` and
  `has_child_nodes()` scanned every registered node and re-canonicalized every path on
  each call; with one Install per bundle that is quadratic. A directory index maintained
  at node registration replaces the scan: 300 plugin bundles went from 19.2s to 0.6s of
  `pcons generate`, with a byte-identical `build.ninja`.
- `check_header(defines=["FOO=1"])` emitted `#define FOO=1`, which defines nothing. Both
  it and the new macro probe now share one helper that renders `NAME=value` correctly.
- **Path flags whose argument is a separate token are relativized.** `["-isystem",
  "/abs/path"]` — the spelling clang documents — previously passed through untouched,
  quietly baking absolute paths into `build.ninja` and breaking relocatability. Which
  flags carry paths is now toolchain knowledge (`Toolchain.get_path_flags()`) rather
  than a hardcoded list in the generator. An absolute path from inside the project tree
  that survives into a flag pcons doesn't recognize now warns instead of passing
  silently.
- **A generated source no longer drags its producer's inputs onto its consumers.** The
  object compiled from a generated file was picking up that file's producing-edge
  inputs as implicit dependencies, so any change to the generator's input recompiled
  every consumer even when the generated file came back byte-identical — defeating
  `restat`.
- **Shell operators in ninja commands work on Windows.** Ninja hands a command to
  `CreateProcess` directly there — there is no shell — so `a && b` reached `a` as the
  literal arguments `&&` and `b` and silently did half the work. This affected
  `post_build()` commands and any `env.Command` using `&&`, `|`, or redirection. Such
  commands are now routed through `cmd.exe /s /c`; commands that need no shell are
  untouched, and Unix (where ninja always uses `/bin/sh`) is unaffected.
- **Makefile generator**: `depends=` on a source-tree file emitted an unresolvable
  build-dir-relative path; a `Command` with several outputs declared a rule for only the
  first; and `post_build` commands substituted `$out`/`$in` with paths that weren't
  relative to where make runs.
- Multi-output commands no longer emit unused ninja rules for their secondary outputs.

## [0.24.0] - 2026-07-31

### Changed

- **A sub-project's `root_dir` and `build_dir` now refer to its own directories**
  rather than the top-level project's. A library's `pcons-build.py` can read
  `project.root_dir` for its sources and `project.build_dir` for generated files
  and get the right answers whether it is run directly or pulled in with
  `add_subdirectory()` — no separate vocabulary for the embedded case. Node paths
  remain anchored at the top-level root, so generators are unaffected.
- `default_environment` falls back to the enclosing project's when a sub-project
  registers none, so a library nested several levels down still finds the
  toolchain the top-level build set up.
- Examples may declare `test.standalone_subdirs`, and the suite then builds those
  subdirectories on their own as well as embedded. `examples/13_subdirs` covers
  both, including a library nested two levels down.

### Fixed

- `generate_pc_file()` now walks the full dependency closure: pkg-config
  dependencies become `Requires:`, and dependencies without a `.pc` of their own
  contribute their usage requirements directly. Sibling libraries are linked by
  name.
- `PCONS_BUILD_DIR` in the environment is honored again. An explicit `-B` wins.
- Absolute source paths in a subproject (`add_subdirectory()`) no longer lose the
  subproject directory, which made the build fail with a missing-source error.
  Relative paths were unaffected.

### Changed

- Builders accept any sequence for `sources=` and `resources=`, so `list[Path]`
  no longer trips type checkers. Same for `find_package(components=)`.
- `find_package()` with the default `required=True` is typed as returning
  `Target`, not `Target | None`.
- `Target` is exported from the top-level `pcons` namespace.

## [0.23.1] - 2026-07-30

### Fixed

- `find_qt()` now adds `/EHsc` to the MSVC-family platform requirements. Qt ≥ 6.5
  headers use `throw` unconditionally, and cl/clang-cl compile with exceptions
  disabled by default, so Qt builds on Windows failed with
  "cannot use 'throw' with exceptions disabled".

## [0.23.0] - 2026-07-30

### Added

- **First-class Qt 6 support** (see `docs/qt.md`). A Qt Widgets app is a five-line build script:

  ```python
  qt = find_qt(project, env, modules=["Widgets"])
  app = project.QtProgram(
      "myapp",
      env,
      sources=["main.cpp", "mainwindow.cpp", "mainwindow.ui", "icons.qrc"],
      link=[qt.Widgets],
  )
  ```

  - `find_qt()` locates Qt via pkg-config or qtpaths introspection (Linux distro packages, Homebrew, the official installer, Windows) and returns modules as linkable targets. Platform quirks are baked in: macOS framework linking, MSVC's required `/Zc:__cplusplus /permissive-`, Windows debug `d`-suffix libraries, the Apple-Silicon `qyieldcpu.h` workaround for Qt < 6.10.
  - `QtProgram` / `QtSharedLibrary` / `QtStaticLibrary` take `.ui` and `.qrc` files directly in `sources` and find `Q_OBJECT` classes automatically (automoc) — including via angle includes, headers listed in `sources`, linked libraries' public include dirs, and sibling-repo include dirs.
  - `QtQmlModule` builds a QML module in one call: `QML_ELEMENT` types register via qmltyperegistrar, the `qmldir` is synthesized, and QML files embed under `:/qt/qml/<uri>/` so `engine.loadFromModule(uri, "Main")` just works — no plugin/backing-target split.
  - `QtResources` embeds files from a Python list — no `.qrc` XML.
  - `QtTranslations` compiles `.ts` catalogs and embeds the `.qm` files; `ninja lupdate` refreshes catalogs on request.
  - `QtDeploy` wires `ninja deploy` to macdeployqt or windeployqt.
  - Low-level builders (`env.qt.Moc/Uic/Rcc`) expose each step individually.

  Automoc runs at generate time (never during the build) and common mistakes fail loudly with actionable messages instead of surfacing as vtable link errors; the Qt section in `COMPARISONS.md` details how this differs from CMake's AUTOMOC. Tested on macOS (Homebrew Qt 6.9) and Windows (official Qt 6.4, MSVC/clang-cl); see examples `52`–`56`.

- **`Target.build_by_default = False`** marks utility targets (doc generation, formatters, `lupdate`, `deploy`, ...): excluded from `ninja all` and implicit defaults, built only when requested by name or listed in `Default()`.

- **`CC`/`CXX`/`FC`/`AR`/`SWIFTC`/`CUDACXX`/`RC` environment variables select tools**, following the make/autoconf/CMake/Meson convention: `CXX=g++-15 pcons` just works, with no build-script changes. The variables are authoritative — a set value selects that command (a missing one is an error, never a silent fall-through), `toolchain="c"` auto-detection follows `$CXX`/`$CC` to the named compiler's family (identified by `--version` sniff, so macOS's clang-in-`g++`-clothing is classified correctly), a contradictory explicit toolchain (`CXX=g++-15` + `toolchain="msvc"`) raises, and `env.explain()` attributes the result (`cxx.cmd <- $CXX`). Script assignments and cross presets still win; SDK-owned toolchains (emscripten, wasi) deliberately ignore the variables. `CFLAGS`-style flag variables are intentionally not read.

- **New feature presets: `openmp`, `pthread`, `coverage`, `fast-math`**: realized per toolchain (`-fopenmp` vs `/openmp`, `-ffast-math` vs `/fp:fast`, …). `openmp` is detected, not assumed — on Apple clang (which ships the pragmas but no runtime) it finds Homebrew's libomp and applies the `-Xclang -fopenmp` + `-lomp` realization automatically, and on clang-cl (whose `/openmp` embeds no defaultlib directive, unlike MSVC's vcomp) it links the libomp.lib shipped next to the compiler; wasm toolchains deliberately don't offer it.
- **`env.has_preset(name)`**: reports whether `apply_preset(name)` would land contributions here, without raising — the guard for optional features, mirroring CMake's optional `find_package`: `if env.has_preset("openmp"): env.apply_preset("openmp")`. Applying a declared-but-unavailable feature now raises a clear "not available" error (pointing at `has_preset`) instead of "Unknown preset". Preset names get IDE completion via a generated `KnownFeaturePreset` Literal.

- **`ios()` cross preset now works for C/C++/Objective-C++**: with the LLVM toolchain, the preset sets `--target` on compile *and* link, and the iPhoneOS (or iPhoneSimulator) SDK is resolved via `xcrun` automatically — same out-of-the-box experience as Swift. New example `51_ios_objcxx` builds a mixed C++/Objective-C++ iOS binary linking Foundation.
- **Windows arm64 cross-compilation via `env.set_target_arch("arm64")`**: on an x64 host, MSVC now selects the cross toolset itself — `bin/Hostx64/arm64/cl.exe` plus the matching VC and Windows SDK `arm64` library directories — instead of only adding `/MACHINE:ARM64` and requiring the right `vcvars` dev shell. clang-cl gets the cross library directories the same way (its single binary retargets via `--target`). A missing cross toolset is a clear error naming the Visual Studio Installer component to add.

### Fixed

- **`create_pkg` works with `.app` bundle sources**: packaging an application bundle (the normal way to ship a macOS GUI app, e.g. a Qt app after `QtDeploy`) failed because the generated component plist lacked the `RootRelativeBundlePath` key pkgbuild requires; the plist now includes each bundle's payload-relative path.
- **Registry-detected toolchains pin absolute tool paths**: `Environment(toolchain="c")` used to emit bare command names (`clang++`) into the generated build files, so running ninja with a different `PATH` than generation could silently use a different compiler than the one detection found. Default tool commands are now resolved to their absolute `PATH` location at setup, matching what configure-based detection already did.

### Changed

- **One generator path contract**: the "paths as seen from the build directory" rule is implemented once (`pcons.core.paths.execution_relative`) and shared by the Ninja and Makefile generators instead of being re-derived in each; the contract (and compile_commands.json's deliberately different project-root convention) is documented in ARCHITECTURE.md.
- **Package-finder chain has a stated contract**: precedence is insertion order (custom finders prepend), the winning source is recorded as `found_by`, an unavailable finder is skipped with a warning at registration instead of silently never matching, negative `find_package(..., required=False)` results are cached (no repeated subprocess probes), and debug logging shows which finder answered or passed on each package.
- **Generation contract documented**: auxiliary generators (dot, mermaid, metadata) are additive companions — a top-level project always gets a build generation unless a build generator (Ninja/Make/Xcode) was explicitly requested, and `PCONS_GENERATOR`/`--generator` is the way to run an auxiliary generator alone. `generate(root_symlink=False)` now keeps `compile_commands.json` strictly inside the build dir (the project-root convenience symlink is documented, including last-writer-wins under multiple configurations).
- **Variants switch instead of refusing**: presets in an exclusive group (like build variants) now act as a knob — applying another replaces the previous one, un-applying its flags/defines first. `set_variant("release")` then `set_variant("debug")` switches cleanly, `set_variant` is idempotent, and clone-then-retune works at any point (previously it raised if the base already had a variant). Group presets must be purely additive (a `cmd` contribution is rejected at apply time); cloning remains the way to build multiple variants side by side.
- **Configure checks are cross-correct and compile-time only**: checks now compile with the environment tool's flags, so a cross preset's `--target`/`-isysroot` applies to every probe — `check_type_size("void*")` under a wasm32 target answers 4, not the host's 8. `config.check_sizeof()` delegates to the compiler-based probe (new required `env=` argument; the host-`ctypes` fallback that silently answered with host sizes is gone). Check caches are keyed by a compiler+flags signature and `find_program` results by a PATH signature, so switching presets or PATH re-probes instead of reusing stale answers. Configure remains execution-free by design — correct under cross-compilation with no emulator machinery.
- **`CrossPreset.tool_cmds` replaces the CC/CXX-only `env_vars` vocabulary**: per-tool command overrides keyed by pcons tool names (`cc`, `cxx`, `link`, `ar`, ...), so binary-retargeted presets can repoint any tool — `android()` now repoints the linker and archiver (`llvm-ar`) too. `env_vars` remains as a deprecated alias (CC→cc, CXX→cxx, LD→link, AR→ar).
- **WebAssembly cross presets require the wasm toolchains**: `emscripten()`/`wasi_sdk()` applied to a native toolchain used to half-apply (compile with emcc, link with the host driver, no diagnostic); they now raise, directing to `toolchain="emscripten"`/`"wasi"`. On those toolchains the presets keep applying their flags (e.g. `pyodide()` side modules).
- **Toolchain SDK wiring is attributable**: new `Toolchain.setup_presets()` hook — WASI and Emscripten declare their SDK tool commands and sysroot as named presets ("wasi-sdk", "emsdk") applied after the explain() baseline, so `env.explain()` shows e.g. `cc.cmd <- wasi-sdk` instead of untraceable mutations. WASI's `sysroot_flag` template plumbing is gone; the sysroot rides ordinary flags.
- **`env.use(package)` and `target.link(...)` share one path**: a package's vocabulary translates to `UsageRequirements` in one place (`requirements_from_package`), and `use()` applies it with the same order-preserving, flag-pair-aware dedup that target resolution uses — repeated `use()` no longer duplicates `-I`/`-l`, and passing a build `Target` in link requirements fails fast pointing at `target.link()`.
- **Preset application follows a documented contract** (new "Preset application" section in `docs/presets.md`): a preset applies fully or raises. A `cmd` contribution to a missing tool is an error (dropping a compiler swap silently un-crosses a build), a preset none of whose contributions land is an error, unknown preset names raise instead of warning, and an arch no toolchain can realize raises (on Linux, `set_target_arch` points you at `linux_cross()`; wasm toolchains reject any arch but `wasm32` instead of silently coercing). `env.target_arch` is now written only by `set_target_arch`, and identical presets resolved by several toolchains apply once (no more doubled `-Werror`/`-arch` with `add_toolchain`). Contributed presets get all of this for free — the machinery enforces the contract; authors still just return contributions or `None`.
- **Fortran variants now work**: `set_variant("debug")`/`("release")` on the gfortran toolchain previously contributed flags only to `cc`/`cxx` — tools it doesn't have — so Fortran variants silently did nothing. Variants now realize on the same tools as feature presets (`fc`), a bug surfaced by the new zero-effect rule.
- **Cross presets follow a documented contract** (new "Cross-compilation targets" section in `docs/presets.md`): a preset's `arch` is metadata only and never becomes a flag (previously it could leak ecosystem arch names into `-arch` on macOS hosts); unrealizable combinations now fail fast with actionable errors instead of silently misbuilding (GCC + a triple-only preset, MSVC/clang-cl + any cross preset — CPU selection on Windows is `set_target_arch`'s job); the unused `CrossPreset.sdk_path` field is removed (use `sysroot`).

## [0.22.0] - 2026-07-19

### Added

- **Toolchains can now be selected by name**: `project.Environment(toolchain="c")` auto-detects a C/C++ toolchain (no `find_c_toolchain` import needed), a specific name like `"gcc"` or `"msvc"` requires that toolchain, and a list like `["msvc", "clang-cl"]` is a preference order. Works for all registered toolchains (`"fortran"`, `"cuda"`, `"wasi"`, `"emscripten"`, `"cython"`, ...) and for `env.add_toolchain("cuda")`. Unknown names fail fast listing every registered name. IDE autocompletion comes from a generated `KnownToolchain` Literal type scraped from the toolchain registry; the finder functions remain available for programmatic use.
- **`env.toolchain`**: public accessor for the environment's primary toolchain (e.g. `env.toolchain.name`), complementing the existing `env.toolchains` list.
- **Swift support** (`toolchain="swift"`): Swift programs and libraries with whole-module compilation — each target compiles as one Swift module in a single `swiftc` invocation, so files in a target see each other without imports, and importing another target's module is an ordinary dependency (its `.swiftmodule` search path propagates as a usage requirement). Debug/release variants, `werror`, per-file `compile_commands.json` entries for sourcekit-lsp, and `pcons init` adoption of `.swift` sources are all wired in. Bidirectional C/C++ interop: Swift imports C libraries via `module.modulemap`, and `env.swiftc.set_cxx_interop(...)` plus `env.swiftc.interop_header = True` emit a `<Module>-Swift.h` for C++ callers, with mixed-language link driving and Swift-runtime injection handled automatically. Swift also participates in cross presets (`env.apply_cross_preset(ios(...))` builds iOS binaries), `clang_module_map()` generates module maps for importing C libraries, and `env.swiftc.library_evolution = True` emits `.swiftinterface` files for distributable libraries. New examples `46_swift_hello`, `47_swift_library` (with a `Test()` target), `48_swift_cxx_interop`, and `49_swift_ios`. Works on macOS (Xcode), Linux, and Windows (swift.org toolchains); C++-interop header consumption is currently macOS-only. Under the hood this adds a tool-agnostic whole-module mechanism (`SourceHandler.group_sources`) reusable by any module-at-once language.
- **Rust via cargo: `project.CargoBuild()`.** Builds a Rust crate as a `staticlib`, `cdylib`, or `bin` by invoking `cargo build` with `restat=True`, then wraps the result as an `ImportedTarget` so C/C++ consumers can `.link()` it normally. Cargo handles intra-Rust incremental rebuilds; Ninja relinks downstream C/C++ when (and only when) the resulting artifact actually changes. Optional `generate_header=` runs `cbindgen` to produce the C header — pcons wires the header as an implicit dep of consumer compile steps automatically (so `.link()` alone is enough; no manual `.depends()` needed). New `examples/43_rust_cxx_hybrid/` (hand-written FFI header) and `examples/44_rust_cxx_cbindgen/` (cbindgen-generated header) show both styles.
- **Transitive deps with mixed outputs.** `target.link(dep)` now correctly handles deps whose `output_nodes` contain both library files and other artifacts (e.g., a code generator that produces both a `.a` and a `.h`). Library-shaped outputs go on the link command line; everything else flows through as an implicit dep of the consumer's compile and link steps, so generated headers exist before `cpp` runs without the user having to add a separate `.depends()` call.

### Fixed

- **`env.link.libs` now come after usage-requirement libraries on the link line.** Left-to-right static linkers (GNU ld) only pull symbols to satisfy references already seen, so system libs like `pthread`/`dl` must follow the libraries that need them; they were being emitted first (masked on modern glibc, real failures on musl or with other libraries).
- **CargoBuild cross-compilation names artifacts by the target, not the host**: with `target_triple` set, the expected cargo output filename now follows the target platform's convention (e.g. `foo.lib` for `*-windows-msvc`, `foo.wasm` for wasm), so Ninja tracks the file cargo actually writes.
- **`CargoBuild(crate_type="bin")` now works**: it returns the cargo Command target whose output is the built executable (previously every crate type was wrapped as a library, putting a bogus `-l` on consumers' link lines). A Windows `cdylib` also now links via rustc's actual import-library name (`<crate>.dll.lib`).

### Changed

- **`pcons init` now generates a working build script**: it adopts any existing C/C++ sources (top-level and under `src/`, plus an `include/` directory if present) into a real program target, and in an empty directory scaffolds a hello-world starter (C++ by default; `--lang c` for C) so `pcons init && pcons` builds and runs immediately. The generated script carries PEP 723 inline metadata, so `uv run pcons-build.py` also works with nothing installed but uv.
- **Generation is now fully automatic**: creating a top-level `Project` is enough — build files are generated when the script finishes, even when it is run directly with `python` rather than via the `pcons` CLI. Explicit `project.generate()` / `Generator().generate(project)` calls still work but are no longer needed. If the script dies on an unhandled exception (or exits nonzero under the CLI), pending generation is cancelled so build files are never written from a partially-executed script.
- **All examples and docs use the new minimal style**: toolchains selected by name, no explicit generate calls, and `01_hello_c` reduced to the simplest possible three-line build script.

## [0.21.0] - 2026-07-04

### Added

- **Rez integration (`pcons.integrations.rez`)**: two-sided integration with the [rez](https://rez.readthedocs.io) VFX/animation package manager.
  - `rez_environment(env)` and `RezFinder` read a rez resolve from inside a `pcons-build.py` and inject every resolved package's include/lib/define settings into the pcons `Environment`. Packages that don't follow the default `include`/`lib` layout can be described explicitly with a `RezLayout` via the `layouts=` argument.
  - A `pcons` rez `build_system` plugin (registered via `[project.entry-points."rez.plugins.build_system"]`) lets `rez-build` auto-detect packages with a `pcons-build.py` and build them with pcons, exposing `--pcons-generator` / `--pcons-jobs`.
  - New example `45_rez_integration` with worked `hello_lib` (cmake) and `hello_app` (pcons) test rez packages, documented under a new "Integrations" section of the user guide.
- **`target.link_private(*libs)`** adds PRIVATE link dependencies: the target gets the dependency's headers and usage requirements (or, for a string like `"m"`, just the raw link token) without re-exporting anything to its own consumers. The counterpart of `target.link()`, and the recommended replacement for `target.private.link_libs.append(...)`.

### Changed

- **`target.link(*libs)` is un-deprecated and is again the recommended way to add PUBLIC link dependencies** (it re-exports them to consumers, like CMake's plain `target_link_libraries`). It now also accepts raw library-name strings (`app.link(mylib, "m")`). The `target.public.link_libs` / `target.private.link_libs` lists remain fully supported as the low-level form.
- **Removed the non-functional `Configure.check_compile()`/`check_link()` and the `check_header()`/`check_symbol()` methods that depended on them** — they always returned `False`. Use `ToolChecks` for feature checks.

### Security

- **Closed a command-injection hole in Ninja output.** Shell metacharacters (backtick, `;`, `|`, `&`, `$(…)`) in a whitespace-free token — e.g. an attacker-controlled source filename or dependency flag — passed unescaped into the command Ninja runs via `/bin/sh`, so building a malicious project could execute arbitrary commands. The Ninja generator now escapes shell metacharacters (platform-aware: full escaping for `/bin/sh`, quote-neutralization for `cmd.exe`) while still expanding genuine Ninja variables (`$topdir`, `$in`, `$out`).
- **The Windows `msvcup` bootstrap now verifies its download.** `msvcup.exe` was fetched and executed with no integrity check; pcons now pins and verifies its SHA-256 (keyed by release version and host arch) and fails closed — deleting the file, never executing — on a mismatch or an unpinned version.
- **Installer signing passwords no longer leak.** `create_msix` takes the signing password as an environment-variable *name* (`sign_password_env`) resolved at build time, so the literal password no longer appears in `build.ninja` or the process table.

### Fixed

- **Private link dependencies no longer leak to consumers.** A private dependency's public usage requirements (headers, defines) were put on the compile line of everything that transitively linked the target, at any distance; they now stay local, as `link_private()` / `private.link_libs` document.
- **Targets sharing a short name across sub-projects no longer collapse.** Graph algorithms now key on qualified names, so a same-named dependency isn't dropped from the link line, its usage requirements propagate, and two sub-projects defining the same short target name no longer trigger a spurious dependency-cycle error. A `depends()`-only cycle (`A.depends(B); B.depends(A)`) now raises a clear `DependencyCycleError` instead of `RecursionError`.
- **`compile_commands.json` now matches the real build.** Entries render from the resolver's actual, fully-expanded command tokens (the same ones Ninja/Make use), so MSVC/clang-cl databases show the true flags (e.g. `/I`, `/Fo`) instead of hand-assembled GCC-style ones, and flags set on the environment are included.
- **Conan fixes:** custom conanfile names (e.g. `conanfile-ci.txt`) are honored; the MSVC profile sets `compiler.version`/`compiler.runtime`/`runtime_type` (required by Conan 2), so `conan install` works on Windows; the compiler version is detected by running the toolchain's actual compiler (and `sync_profile()` without a toolchain detects it on macOS again, mapping `apple-clang` → `clang`); `.pc` variable substitution is word-boundary-aware (`$prefix` no longer corrupts `$prefix_bin`); a multi-word `PCONS_CONAN`/`conan_cmd` (e.g. `"uvx conan"`) is honored; and a stale-cache install re-runs Conan instead of returning nothing.
- **MSVC toolchain selection is more robust.** Tool and Windows SDK version directories are chosen by numeric version (14.10 > 14.9, 10.0.22621 > 10.0.9200), unparseable names are skipped, and the `vswhere` fallback is host-aware (ARM64 Windows without a developer shell no longer hardcodes x64). On localized MSVC, Ninja `/showIncludes` header-dependency parsing works again (`msvc_deps_prefix` is emitted).
- **Mixed Objective-C++ / CUDA targets link with the right driver** — `.mm`/`.cu` no longer force the C driver and miss libc++/libstdc++. Cross `--target=<triple>` is emitted only for clang-family drivers (GCC rejects it), and CUDA object files use the platform suffix (`.obj` on Windows).
- **macOS bundles and installers fixed.** A string `info_plist` is now written and installed (previously a no-op that produced a bundle with no `Info.plist`); interpolated plist values are XML-escaped; `create_msix` produces the signed file it declares (no more phantom, always-dirty output); and a real macOS staging-path conflict now raises instead of being swallowed.
- **Makefile recipes no longer mangle `$`.** Literal `$` is escaped (`$$`) so flags like `-Wl,-rpath,$ORIGIN` survive Make's own expansion pass.
- **Configuration cache correctness.** Explicit `find_program` hints override cached results; `define()`/`undefine()` state no longer lingers across runs; config headers are written only when changed (an unchanged header doesn't rebuild the world); and `ToolChecks` cache keys include headers/libs (no cross-check collisions) with per-toolchain dispatch so checks work under MSVC/clang-cl.
- **WASM toolchain detection requires a real SDK.** `find_emscripten_toolchain()` no longer falls through to WASI (mislabeling it and emitting `.wasm` instead of `.js`+`.wasm`), and `find_wasi_toolchain()` no longer returns an unusable toolchain when no wasi-sdk is installed.
- **`project.Default()` handles all its argument types** — a `Node` resolves to its owning target, an alias name resolves via the alias table, an unknown name raises a clear error listing known aliases/targets, and a wrong type raises `TypeError` (Nodes were silently dropped and aliases raised a bare `KeyError`).
- **`pcons test` fixes:** `-j0` now runs tests (unlimited) instead of silently reporting a false green; illegal XML control characters are stripped from JUnit output; label filters apply before discovery so excluded tests never launch and `--list` doesn't execute discovery binaries; and the `test` subcommand is located by argument position so an option value equal to `"test"` can't misdirect dispatch.
- **Dependencies with spaces in their paths are tracked correctly** — `copytree` depfile paths are space-escaped, so a staged `my file.txt` is one dependency, not two.
- **A broken optional module no longer aborts every command.** An auto-discovered module that raises any exception at import (not just `ImportError`/`SyntaxError`) is logged and skipped instead of crashing pcons for all projects.

### Contributors

- Jean-Christophe Morin — review feedback on the rez integration.

## [0.20.1] - 2026-06-18

### Fixed

- **Conan/pkg-config packages with multiple macOS frameworks now link correctly.** Resolving a package whose `.pc` `Libs:` listed several frameworks (e.g. `-framework Foundation -framework IOKit -framework CoreGraphics`) collapsed the repeated `-framework` tokens during the transitive-`Requires` merge, leaving the framework names looking like input files and breaking the link. The merge is now pair-aware (and keeps `-Xlinker`-style pass-through directives verbatim).

## [0.20.0] - 2026-06-16

### Added

- **Python packaging: PEP 517 build backend (experimental).** Python extension packages can now use pcons as their build system directly from `pyproject.toml` (`build-backend = "pcons.pyproject"`). Supports building wheels, editable installs (PEP 660 — imports resolve to the build directory, so `ninja` alone picks up changes), and sdists. Honors PEP 621 `[project]` metadata (`requires-python`, `dependencies`). Ninja is requested automatically in isolated builds when not already on PATH. Configure via `[tool.pcons]` (`variant`, `variables`, `install-target`); see the user guide and `examples/50_pyproject` (a nanobind C++ extension with Conan, exercising the full `uv sync` workflow on Linux, macOS, and Windows). Marked experimental: the `[tool.pcons]` keys and the `PCONS_BUILD_WHEEL` convention may still change. (PR #37)
- Importing a C++20 module whose compiled interface exists only under different BMI-sensitive flags is now a clear configure-time error (naming the module, the importer, and the fix), instead of a confusing compiler error at build time.
- **`target.add_dependency(t)`** adds a build-order/requirements dependency on a target that is not a library to link. (PR #41)
- **Contributed feature presets.** `register_preset("scope/name", resolver)` (or the `@preset(...)` decorator) lets third parties add namespaced feature presets that any toolchain can realize — the resolver receives the toolchain and returns contributions (or `None` when not applicable). `apply_preset` resolves toolchain-built-ins first, then the registry; `list_presets()` enumerates contributed presets. Bare (unscoped) names are reserved for pcons built-ins. An `imperative=True` escape hatch lets a preset mutate the environment directly (remove/override a flag, etc.), self-describing for `explain()`. See `docs/presets.md`.
- **Feature presets split into small, composable pieces.** `warnings` no longer forces warnings-as-errors — apply the new orthogonal **`werror`** preset to add `-Werror`/`/WX`. Feature presets now realize on each toolchain's own compile tools, so **`warnings`/`werror` work for Fortran** (gfortran, on the `fc` compiler) and WASM (emscripten/wasi), not just C/C++. See `docs/presets.md` for the preset convention.
- **`env.cxx.set_standard("c++20")`** selects the C++ standard portably, as a tool-namespace setting on `env.cxx` (no C/C++ vocabulary in core). Each toolchain maps it to the right flag — MSVC (which has no `/std:c++23`) maps C++23/26 to `/std:c++latest` — and the `if toolchain.name == "msvc"` standard branches across the C++ examples are gone.
- **`env.explain()` / `env.cc.explain()`** trace where each compiler flag came from — every flag, define, and replaced command is attributed to the variant/feature/cross preset that added it, with toolchain defaults and manual edits shown as `(manual)`.
- **`pyodide()` cross-preset** for building CPython extension modules as Emscripten side modules under the PEP 783 PyEmscripten ABI (`pyemscripten_2025_0`/`2026_0`); pair it with the Emscripten toolchain and let `pyodide-build`/`cibuildwheel` handle wheel packaging.

### Changed

- **BREAKING: link dependencies are now usage requirements.** Append `Target` objects (or library names) to `target.public.link_libs` / `target.private.link_libs`; the scope controls propagation just like `include_dirs` and `defines`, and private link dependencies are now expressible. `target.link(...)` still works but is deprecated (equivalent to appending to `public.link_libs`). `target.dependencies` is now a read-only view — use `add_dependency()` instead of `.append()`. (PR #41)
- **BREAKING: the `warnings` preset no longer implies `-Werror`/`/WX`** — it enables only the warning set (`-Wall -Wextra -Wpedantic`, `/W4`). Apply the new orthogonal `werror` preset to promote warnings to errors.
- **BREAKING: applying a second, differently-named build variant to one environment now raises** instead of silently merging both flag sets. Clone the environment per variant (`env.clone().set_variant(...)`), as the examples already do.
- **BREAKING (custom toolchains only):** feature/variant/target presets are now declared as data — a `FEATURE_PRESETS` dict plus `make_*_preset()` / `_*_contributions()` hooks — instead of overriding `apply_variant`/`apply_preset`/`apply_cross_preset`; the per-family `UNIX_PRESETS`/`MSVC_PRESETS` dicts were renamed to `FEATURE_PRESETS`. See `docs/presets.md`.

### Fixed

- On macOS, toolchain auto-detection no longer mistakes Apple's `gcc` shim (which is actually clang) for a real GCC. `find_c_toolchain(prefer=["gcc"])` now falls through to the next available toolchain instead of configuring clang with GCC assumptions. (PR #37)
- Link inputs are ordered dependents-before-dependencies, as left-to-right linkers (GNU ld) require, and a static library's *private* link dependencies still reach the consumer's final link line (without propagating as usage requirements). (PR #41)
- Targets of nested sub-projects no longer appear once per ancestor in `pcons_metadata.json`, and grandchild projects now get their own entry — fixes duplicated entries in IDE target pickers. (PR #42)
- On Windows, `find_package()` via pkg-config now works when pkg-config is a `.bat`/`.cmd` shim (e.g. Strawberry Perl's): queries are run via the resolved executable path. Previously every query failed silently and packages were reported as not found.
- **Conan packages now work on Windows.** `ConanFinder` parses Conan-generated `.pc` files itself instead of shelling out to whatever `pkg-config` happens to be on PATH (which silently dropped packages with some implementations), finds them in both single- and multi-config `cmake_layout` locations, follows transitive `Requires:`, and handles Conan's quoted Windows paths. A successful install that yields no parseable packages is now a clear error instead of a confusing downstream failure. (PR #40)
- Library directories from imported packages propagate as `link_dirs` and are formatted per-toolchain (`/LIBPATH:` for MSVC, `-L` for GCC/Clang) instead of hardcoded `-L` flags. (PR #40)

### Contributors

- Sylvain Garcia (@Garcia6l20)

## [0.19.0] - 2026-06-04

### Added

- **Install prefix.** `Install()`, `InstallAs()`, and `InstallDir()` now place relative destinations under an install prefix (default `<project-root>/dist`), settable via `pcons PCONS_INSTALL_PREFIX=...`. Rooted destinations are used as-is; `no_prefix=True` keeps a destination inside the build directory. New `install_dir(env, target_type)` helper returns the toolchain's conventional install subdirectory (`bin` for programs, `lib` for libraries; DLLs go in `bin`). (PR #38)
- **Multiple generators per run.** `pcons -G ninja -G metadata` (or `PCONS_GENERATOR=ninja:metadata`) runs several generators in one invocation.
- **C++20 module interfaces can be reused across targets.** Compiled module interfaces (`.gcm`/`.pcm`/`.ifc`) are keyed by a hash of their BMI-sensitive flags (C++ dialect, ABI options, stdlib feature macros) and stored under `cxx_modules/<hash>/`. Targets compiling a module interface with compatible flags share one BMI; targets with an incompatible dialect get their own. Previously, using the same module interface in more than one target failed with a duplicate-rule error. Works on GCC, clang, and MSVC; see `examples/39_bmi_compat`. (PR #39)

### Changed

- **BREAKING: relative `Install()` destinations no longer land in the build directory.** `Install("lib", ...)` now installs to `<project-root>/dist/lib` instead of `build/lib`. Use `no_prefix=True` for the old behavior.
- **Metadata generator schema v2:** `pcons_metadata.json` now serializes all projects (not just the top-level one) and includes qualified target names and subdirectories.
- `Generator().generate(project)` now enqueues generation and runs it once at script exit (or via the CLI), so it can be called anywhere in the script without risking double generation.

### Fixed

- GCC C++ modules builds now rebuild correctly when headers change: header depfiles are kept for non-module translation units, and Ninja rules are no longer merged across edges with different dependency styles. Module dependency scanning also works on Windows now. (PR #38)
- Object-file reuse is now keyed by the compiler command as well as the compile flags. Previously, the same source compiled by two different compilers (or per-env `cmd` overrides) with otherwise identical flags would incorrectly share one object file.
- `pcons build` now propagates the underlying build tool's exit code (e.g. ninja failures).
- `compile_commands.json` now includes compile flags set on the environment.

### Contributors

- Sylvain Garcia (@Garcia6l20)

## [0.18.0] - 2026-05-21

### Added

- **First-class test support.** `project.Test(name, program, ...)` declares tests; `pcons test` (also `ninja test` / `make test`) runs them with parallelism, label/regex filters, JUnit XML, and CTest-style reporting. Supports `depends_on` fixture chains, `should_fail`, `serial`, `timeout`, `disabled`, and `discover="gtest"|"doctest"|"catch2"` which expands one binary into per-case entries at run time. New example `41_fuzzing` + Fuzzing user-guide section cover libFuzzer / AFL++ / Honggfuzz. (PR #29)
- **`add_subdirectory()`** for CMake-style sub-builds; returns named exports as a `SimpleNamespace` (or specific names you ask for). `Project.current` is restored on exit. New targets auto-attach to the current project, and source/include/object paths resolve relative to the owning subdir.
- **Nested `Project()` declarations.** A subdirectory can declare its own `Project(...)` (see `13_subdirs`). Combined with `add_subdirectory()`, this is the supported way to compose multi-project trees.
- **Qualified target names (`project::target`)**: cross-project references disambiguate by qualifying. `Target.qualified_name` is exposed; equality and repr use the qualified form.
- **`pcons.context`**: global accessor for the current project / environment, intended for tooling and extensions.
- **`project.get_target()` / `project.get_targets()`** helpers (with a raising and a `None`-returning overload).
- **Automatic generation.** `pcons-build.py` no longer needs a trailing `project.generate()` — it's invoked implicitly when the script finishes.
- **JSON metadata generator (`-G metadata`).** Writes `pcons_metadata.json` describing targets, deps, sources, outputs, aliases, and (for `Test()` targets) the full `TestSpec` . Drives IDE plugins like [vscode-pcons](https://github.com/Garcia6l20/vscode-pcons).
- **IDE-friendly typed stubs for the dynamic builder / environment API.** Improves type checking and autocompletion. Stubs are generated from the builder registry + each toolchain's new `TOOL_NAMES`.
- **New example `36_cxx_modules_multi_level`**: C++20 modules imported across nested subdirectories.

### Changed

- **BREAKING: `Project(...)` must now be declared before creating any `Target` or `Environment`.** Targets are owned by a project, and the previous implicit-top-level behavior no longer applies.
- **`target.add_sources(...)` and `Target(sources=...)` now behave identically.** Removed an asymmetric `_normalize_sources` step on the constructor path.

### Fixed

- **Xcode: static/shared library deps weren't actually linked.** `_setup_dependencies` created `PBXTargetDependency` entries (build ordering) but never added the library product to the consumer target's `PBXFrameworksBuildPhase`, so links failed. Now wired up in a second pass during project-tree construction. Shared library outputs are also rewritten to `.dylib` for the Xcode generator.
- **Xcode include directories** are now resolved through `target.path_resolver`, so headers in subdirectories work in the generated project.
- **`05_multi_library` on Windows**: `libphysics` gained dllexport/dllimport handling, and the test harness rewrites `.so` → `.dll` so the example runs cross-platform.
- **`install._deduplicate_target_name`**: fixed lookup so installing multiple targets with related names no longer collides.
- **C++20 modules rebuilt unnecessarily after a no-op `generate`.** `cxx_module_scanner` now writes dyndep / module-map files only when content actually changes (sidecar sha256), so ninja doesn't cascade-rebuild downstream targets.
- **C++20 modules: nondeterministic dyndep ordering** entries are now sorted to prevent triggering unexpected rebuilds.

### Contributors

- Sylvain Garcia (@Garcia6l20)
- Gary Oberbrunner (@garyo)

## [0.17.0] - 2026-05-15

### Added

- **`import std;` on GCC.** Completes the cross-toolchain trio after MSVC (0.15) and LLVM/libc++ (0.16). The synthesized std module is built once with the user's `-std=` and ABI-sensitive flags carried through, then linked into importers. CI exercises this against gcc-15.

- **`#include` dependency tracking inside C++20 module interface units.** Touching a header `#include`d from a module's global module fragment now rebuilds the module and its consumers on all three toolchains (GCC via a new per-TU scan step, MSVC via `/showIncludes` parsing, LLVM via the existing `-MD -MF`). `cxx_modules.dyndep` still handles inter-module ordering — the two are complementary.

- **New example `35_cxx_modules_deps`**: regression test for module `#include` tracking — two interfaces sharing a header, with rebuild assertions on each input.

### Improved

- **More ABI-sensitive flags carried into GCC's std-module compile**, matching the MSVC/LLVM passthrough behavior shipped in 0.15 / 0.16.

### Fixed

- **Code-generator outputs now reach consuming compile steps.** When target A links target B, non-library outputs from B (e.g., a generated header) were being passed to A's linker as explicit inputs and never reached A's compile steps. They are now routed as implicit deps on both the link and the compiles — so generated headers exist before `cpp` runs, and the linker doesn't choke on a `.h`.

- **Ninja generator: implicit deps emit correct paths.** Source files outside the build dir now get the `$topdir/` prefix needed for ninja to locate them; deps inside the build dir (e.g., a generated `.dyndep` file) emit the build-relative path so they match references like the `dyndep = ...` directive.

- **GCC std-module source lookup** tolerates the include-trace command exiting non-zero with "module control-line cannot be in included file" (the resolution is still on the first stderr line).

- **LLVM `import std;` manifest lookup** now finds both the modern `libc++.modules.json` and the older `c++/libc++.modules.json` layouts.

### Docs

- **README**: pointer to an experimental Rust/Go interop branch (Rust crates linked into C/C++ via `cargo build` + optional `cbindgen`). [File an issue](https://github.com/DarkStarSystems/pcons/issues) if you want it.

## [0.16.0] - 2026-05-04

### Added

- **`import std;` / `import std.compat;` on clang/libc++.** Brings the LLVM toolchain to parity with MSVC (shipped in 0.15.0). When the scanner reports a TU requiring `std`, pcons queries the available clang for `libc++.modules.json` (`clang++ -stdlib=libc++ -print-file-name=c++/libc++.modules.json`), parses it to find `std.cppm` and the system include directories, synthesizes a build node that compiles the std module with the user's `-std=` / `-stdlib=` flags, and links the resulting `.o` into every target whose TUs import `std`. Requires Homebrew LLVM on macOS (Apple Clang doesn't ship the manifest yet) or libc++-dev (≥ 18) on Linux.
- **New example `32_cxx_import_std`**: a C++23 program built with `import std;` — exercises the std-module wiring on both MSVC and clang/libc++. Self-skips on platforms without a usable std module.

### Improved

- **ABI-flag passthrough on the std-module compile.** Both MSVC and clang now categorize the user's compile flags into a passthrough spec (`select_std_module_flags` in `cxx_module_scanner`) and carry only the ABI-affecting ones onto the std-module build:
  - On clang: `-std=`, `-stdlib=`, `-fexceptions`/`-fno-exceptions`, `-frtti`/`-fno-rtti`, `-fexperimental-library`, `-isysroot`, `--target=`, `-arch`, `-march=`, plus any user `-D_LIBCPP_*` define (so `_LIBCPP_HARDENING_MODE` and similar libc++ feature-test macros stay in sync between std.pcm and consumers).
  - On MSVC: `/MD`, `/MDd`, `/MT`, `/MTd` (runtime library — was a real ABI footgun previously), `/EHs*`, `/GR`/`/GR-`, `/permissive`/`/permissive-`, `/await*`, `/clr*`, `/Zc:*`, `/std:*`, `/arch:*`, plus user `/D_HAS_*`, `/D_ITERATOR_DEBUG_LEVEL`, `/D_CONTAINER_DEBUG_LEVEL`, `/D_SECURE_SCL`, `/D_CRT_*` defines (so iterator debug level matches between std.ifc and consumers — mismatches here corrupt the heap).
  - User defines also get pulled from `env.cxx.defines`, not only `env.cxx.flags`.
- **Reject unknown libc++ manifest versions.** `libc++.modules.json` declares `version` for breaking format changes; pcons now refuses to parse a future version rather than silently misinterpret it.
- **Suppress `-Wreserved-user-defined-literal`** on the clang std-module compile (libc++'s `std.cppm` uses reserved UDLs that would fail under user `-Werror`).

### Refactor

- `wire_std_into_targets` (the helper that links the synthesized std-module `.o`/`.obj` into every importing target) moved from `pcons/toolchains/msvc.py` to `pcons/toolchains/cxx_module_scanner.py` so both toolchains share one implementation.

## [0.15.0] - 2026-05-04

### Added

- **Recognize `.ixx`, `.cxxm`, `.c++m` as C++20 module interface units** (in addition to existing `.cppm`). MSVC's preferred `.ixx` extension now works out of the box. The LLVM toolchain forces clang into module mode with `-x c++-module` so any of these extensions compile correctly with clang as well.
- **`import std;` / `import std.compat;` on MSVC.** When the scanner reports a TU requiring the `std` or `std.compat` logical module, pcons synthesizes a build node for `%VCToolsInstallDir%/modules/std.ixx` (or `std.compat.ixx`), wires its `.ifc` into the dyndep file so importers compile correctly, and adds the resulting `.obj` to the link inputs of every target whose TUs import it. The user's `/std:*` flag (default `/std:c++latest`) is propagated to the std-module compile.
- **`env.cxx.modules = True` opt-in for module scanning.** Targets whose module units live in `.cpp`/`.cc` files (e.g., fmtlib's `src/fmt.cc` — its primary interface) or whose only module use is `import std;` from a `.cpp` file can now request scanning explicitly. The historical extension-driven trigger (any source with a `.cppm`/`.ixx`/`.cxxm`/`.c++m` extension auto-enables scanning for that env) is preserved as the default, and scanning is restricted per-env so unrelated targets in the same project don't pay the scan cost.
- **New example `30_cxx_partitions`**: primary interface in `.cppm`, partition interface in `.cpp` (`export module M:P;`), internal partition in `.cpp` (`module M:P;`), module implementation unit, and a consumer. Exercises the scan-driven module detection on both LLVM and MSVC.
- **New example `31_cxx_modules_optin`**: target whose primary module interface lives in a `.cpp` file, opting in via `env.cxx.modules = True`. Documents the fmtlib-style layout.
- **`--ninja=PROG` flag (and `NINJA` env var) to swap in ninja-compatible runners.** Lets users build with [n2](https://github.com/evmar/n2) (or any other ninja-compatible tool) for content-hash–based rebuilds, complementing the existing `ccache`/`sccache` support.
- **Release artifacts are signed with [Sigstore](https://www.sigstore.dev/).** The sdist and wheel are signed keylessly via GitHub Actions OIDC, and `.sigstore.json` bundles are attached to each GitHub release. README documents how to verify a downloaded artifact with `cosign`. (PyPI uploads remain unsigned because PyPI removed support for external signature bundles.)

### Changed

- **C++20 module compilation is now scan-driven, not extension-driven.** The C++ module scanner (`cl /scanDependencies` for MSVC, `clang-scan-deps` for LLVM) now runs at *configure* time, and its P1689R5 output drives per-source flag injection. This means partition units that live in `.cpp` files (e.g., a partition interface `export module M:P;` or an internal partition `module M:P;`) are detected and compiled correctly even though their extension doesn't mark them as modules. The MSVC toolchain now emits `/internalPartition` (instead of `/interface`, which is incompatible) for partition implementation units that the scanner reports with `is-interface: false`. IFC/PCM filenames are derived from the logical module name, so partitions like `M:P` resolve to `<moddir>/M-P.ifc`. The Ninja `dyndep` file is generated once at configure time; the build-time scanner build node is gone.

### Fixed

- **`Install()` and `Tarfile()` no longer pull in intermediate object files when given a `Target` source.** `_resolve_sources` was walking `target.nodes` (which includes intermediates) instead of `target.output_nodes`; `project.Install("dest", [program])` was copying `.o` files next to the binary, and tarballs were bundling them in.
- **Better error when the C++ module scanner is missing from PATH.** `clang-scan-deps` / `cl.exe` not found at configure time now raises `CxxModuleScannerNotFound` with platform-specific install hints (vcvars64.bat for MSVC, package commands for clang-scan-deps), instead of silently producing empty dyndep files and confusing downstream build failures.

## [0.14.1] - 2026-04-15

### Added

- **New example `34_multi_build_dir`**: Demonstrates CMake-style separate build directories per variant (`build/debug/`, `build/release/`) using `get_variant()`. Complements example 03 which uses `output_prefix` for variants in a single build directory.

- **Test harness `variants` support**: Examples can now specify `variants = ["debug", "release"]` in `test.toml` to run the build script once per variant, testing multi-variant workflows.

### Fixed

- **`env.link.flags` no longer dropped when target has `public.link_flags`**: Setting `target.public.link_flags` was replacing `env.link.flags` instead of merging with them, making env-level link flags (e.g., `-fsanitize=address`) unreliable. Fixed for both Unix and MSVC toolchains.

## [0.14.0] - 2026-04-14

### Added

- **`PathToken` exported from top-level `pcons` package**: Allows embedding paths inside arbitrary flags (e.g., `-Wl,-force_load,<path>`) with proper generator-relative path handling. See new example `33_path_in_flags`.

### Fixed

- **`PathToken.relativize()` now respects `path_type`**: Build-relative and absolute paths are no longer incorrectly transformed by the generator's relativizer (e.g., `path_type="build"` no longer gets a `$topdir/` prefix in Ninja output).

- **Multi-component `build_dir` paths (e.g., `build/release`) now work correctly**: The Ninja generator was only stripping the last component of the build directory prefix from output paths, causing double-nested paths like `build/release/build/release/libfoo.a`. Fixed in the Ninja generator, project node resolution, and path normalization warnings.

## [0.13.0] - 2026-04-07

### Added

- **`output_prefix` and `output_suffix` on targets**: Override platform-default prefix/suffix independently (e.g., `target.output_prefix = ""` to remove the `lib` prefix on Linux). Works alongside `output_name` which sets the base name.

- **`get_output_prefix()` / `get_output_suffix()` toolchain methods**: Toolchains can now override platform naming conventions per target type. Used by Emscripten (`.js` programs) and WASI (`.wasm` programs) toolchains.

- **`get_platform()` exported from top-level `pcons` package**: No longer need to import from `pcons.configure.platform`.

- **CMake-to-pcons porting guide**: New `docs/porting-from-cmake.md` with side-by-side command reference, detailed pattern mappings, debugging tips, and common gotchas.

### Changed

- **BREAKING: `output_name` is now a base name, not a raw filename**: `target.output_name = "foo"` produces `libfoo.so` (not `foo`), matching CMake's `OUTPUT_NAME` semantics. Platform prefix and suffix are always applied. Use `output_prefix`/`output_suffix` to override them.

### Improved

- **`check_flag()` now adds `-Werror` / `/WX` automatically**: Compiler flag checks no longer silently pass for unknown flags on Clang (which accepts unknown `-Wno-*` flags without error by default). Detects MSVC/clang-cl toolchains and uses `/WX` instead.

- **`link_libs` vs `link_flags` documentation**: User guide and architecture docs now clearly explain that `link_libs` is for `-l` libraries (placed after objects) and `link_flags` is for other linker flags (placed before objects).

## [0.12.1] - 2026-04-07

### Added

- **LaTeX contrib toolchain**: New `latexmk`-based toolchain for building LaTeX documents, with documentation and CI testing.

- **User error experience test suite**: 48 tests covering common user mistakes, ensuring clear error messages for misuse.

### Improved

- **Input validation for common errors**: Toolchain type mismatches, incorrect flag types, post-resolve mutation attempts, no-toolchain compilation, and unknown variant names now raise clear, actionable error messages instead of confusing failures.

- **UsageRequirements values validated**: Passing a string instead of a list (e.g., `target.public.defines = "-DFOO"`) now raises an immediate error with guidance.

- **Command() template variable validation**: Unknown `$variables` in `Command()` templates are now caught at build-description time, not at ninja-run time.

### Fixed

- **ReadTheDocs build**: Fixed pcons installation and `target_type` string rendering in documentation.

### CI

- Bumped `wasi-sdk` from v30 to v32.
- Bumped `mymindstorm/setup-emsdk` from 14 to 15.

## [0.12.0] - 2026-04-05

### Added

- **`project.generate_pc_file()` for pkg-config `.pc` generation**: Targets can now generate `.pc` files for downstream consumers. Handles prefix-relative paths, external include directories, and library flags automatically.

- **`target.nodes` computed property**: Returns all nodes (intermediate + output) for a target, convenient for dependency inspection.

- **`Alias()` accepts list arguments**: `project.Alias("name", [target1, target2])` now works in addition to `project.Alias("name", target1, target2)`.

- **Automatic `uvx ninja` fallback**: When `ninja` is not in PATH, pcons now falls back to running it via `uvx ninja`, so users with `uv` installed don't need a separate ninja installation.

- **MSVC detection via `vswhere`**: When `cl.exe` is not in PATH, pcons now finds Visual Studio installations via `vswhere.exe`, improving out-of-the-box Windows experience.

- **MSVC `link.exe`/`lib.exe` resolution**: When other tools shadow MSVC's `link.exe` or `lib.exe` in PATH (e.g., Cygwin, Git for Windows), pcons now resolves them from the Visual Studio installation directory.

### Changed

- **`object_nodes` renamed to `intermediate_nodes`**: Better reflects that these are not always object files (e.g., archive or custom tool intermediates).

- **`TargetType` enum replaced with plain strings**: `target.target_type` is now a simple string (`"program"`, `"static_library"`, etc.) instead of an enum value.

- **Core is now fully tool-agnostic**: All C/C++ compile-link logic has been extracted from `core/resolver.py` into `tools/compile_link.py` via a factory dispatch system. `UsageRequirements` is now generic and extensible with dict-based storage. The core knows nothing about compilers, linkers, or languages.

### Fixed

- **`.pc` file include paths**: External include directories (outside the install prefix) are now correctly emitted as absolute `-I` flags in the `Cflags` field.

## [0.11.0] - 2026-04-02

### Added

- **`project.generate()` convenience method**: Replaces the `Generator().generate(project)` pattern — build scripts no longer need to import `Generator`. Selects the right backend (ninja/make/xcode) from CLI flags or environment variables.

- **Smarter `Project()` defaults**: `build_dir` defaults to `PCONS_BUILD_DIR` env var (set by the CLI), and `root_dir` is inferred from the calling script's directory via stack inspection. Build scripts no longer need `Path(__file__).parent` or `os.environ.get("PCONS_BUILD_DIR", "build")` boilerplate.

- **Ninja `restat` support**: `env.Command(..., restat=True)` tells Ninja to re-check output timestamps after running a command. If the output didn't actually change, downstream rebuilds are skipped.

- **`target.depends()` for non-linked dependencies**: Targets can now declare implicit dependencies that propagate public usage requirements (includes, defines) without adding outputs to the linker command. Useful for generated headers.

- **`cppstd` parameter for `ConanFinder.sync_profile()`**: Sets `compiler.cppstd` in the Conan profile. Can be specified explicitly (`cppstd="23"`) or inferred automatically from `env.cxx.flags` (e.g., `-std=c++23`). Many Conan packages require this setting.

- **`PackageDescription` and `ImportedTarget` exported from top-level `pcons` package**: Users can now write `from pcons import ImportedTarget, PackageDescription` instead of importing from subpackages.

- **`pcons-fetch` header-only packages**: `build="none"` in deps.toml skips the build step for header-only libraries, using the source directory directly as the install prefix.

- **`pcons-fetch` commit SHA pinning**: Git refs that look like commit SHAs now trigger a full clone + checkout instead of `--depth=1 --branch`, which only works for branch/tag names.

### Fixed

- **Link flags no longer leak into `ar` commands**: When a `StaticLibrary` depended on an `ImportedTarget` with `-L`, `-pthread`, or other link flags, those incorrectly appeared in the archiver command. The archiver (`ar` / `lib.exe`) only accepts object files.

- **`pcons-fetch` git URL detection with `@ref` suffix**: URLs like `https://...repo.git@main` are now correctly detected as git repos. Previously `endswith(".git")` failed because the URL ends with `@main`.

- **`pcons-fetch`**: Prefer `.pc` files over directory scanning when generating package descriptions.

### Improved

- **Simplified examples**: Removed boilerplate from all 30+ example build scripts. The minimal hello_c example is now 6 lines of code with a single import.

- **Package management documentation**: New "Header-Only and Manual Packages" section in the user guide. `sync_profile()` reference with all parameters. Updated `ImportedTarget` docstring to show `find_package()` + `link()` pattern instead of manual flag copying.

- **ARCHITECTURE.md**: Replaced stale planned-API examples with current working API. Updated status notes for package management features that are now fully implemented.

## [0.10.0] - 2026-04-01

### Added

- **MSVC C++20 module support**: `.cppm` module interface units are now handled by `MsvcToolchain` using `cl.exe /scanDependencies` for dependency scanning and Ninja dyndep for correct build ordering. Includes a dedicated `MsvcCxxCompiler` with proper `$cxx.*` namespace and correct linker command handling (MSVC's `link.exe` is separate from `cl.exe`, unlike GCC/Clang).

- **`pcons-fetch` SHA-256 verification**: Archive downloads now support an optional `sha256` field in `deps.toml`. When present, the downloaded archive is verified before extraction and aborts on mismatch.

- **Safe archive extraction in `pcons-fetch`**: Archive extraction now rejects path traversal (`../`), absolute paths, and symlink/hardlink escape tricks in both tar and zip archives.

### Fixed

- **CLI environment restoration**: `run_script()` now properly saves and restores pre-existing environment variables instead of unconditionally deleting them. Previously, running pcons could clobber `PCONS_BUILD_DIR` or other env vars set by an outer invocation.

- **ReadTheDocs build**: Fixed import error by lazily importing `pbxproj` in `XcodeGenerator`, which is an optional dependency not available in the docs build environment.

- **pkg-config version comparison**: Strict inequalities (`>`, `<`) are now handled correctly with a custom version comparator, instead of being silently mapped to `>=`/`<=` via pkg-config flags.

- **Type safety cleanup**: Replaced `type: ignore` comments with proper `cast()` calls across toolchains, Xcode generator, and builder code. `BuildInfo` is now a dataclass instead of a raw dict.

## [0.9.0] - 2026-03-20

### Added

- **Fortran toolchain (`gfortran`)**: Full GNU Fortran support via `find_fortran_toolchain()`. Includes compiler, archiver, and linker tools; supports all standard Fortran source extensions (`.f90`, `.f95`, `.f03`, `.f08`, `.f18`, `.F`, `.F90`, `.f`, `.for`, `.ftn`).

- **Ninja dyndep for Fortran module dependencies**: Correct build ordering for projects using Fortran `MODULE` / `USE` statements. A configure-time manifest is written and a build-time Python scanner (`pcons.toolchains.fortran_scanner`) produces a `.dyndep` file consumed by Ninja (requires Ninja ≥ 1.10).

- **Mixed-language C++/Fortran builds**: `env.add_toolchain()` now supports mixing Fortran with C/C++ in a single target. Runtime libraries are automatically injected in both directions — gfortran as primary linker adds `-lc++`/`-lstdc++` for C++ objects; g++/clang++ as primary linker adds `-lgfortran` for Fortran objects. On macOS the gfortran library directory is also injected automatically.

- **C++20 named modules (LLVM toolchain)**: `.cppm` module interface units are now handled by `LlvmToolchain`. The single-step compile (`-fmodule-output=`) produces both the `.pcm` precompiled module and the object file, exactly like Fortran's `-J modules`. A build-time scanner (`pcons.toolchains.cxx_module_scanner`) calls `clang-scan-deps -format=p1689` to discover dependencies and writes a Ninja dyndep file for correct build ordering (requires `clang-scan-deps` and Ninja ≥ 1.10).

- **`after_resolve()` hook in toolchain protocol**: `BaseToolchain` now defines an optional `after_resolve(project, source_obj_by_language)` hook called after all targets are resolved but before command expansion. Toolchains override this to inspect or modify the build graph (used by both Fortran and C++20 module support).

- **Five new examples**:
  - `25_fortran_hello` — simple "Hello from Fortran!" program
  - `26_fortran_modules` — Fortran MODULE / USE with correct dyndep ordering
  - `27_fortran_calls_cxx` — Fortran primary calling C++ via `BIND(C)` (gfortran links, C++ runtime injected)
  - `28_cxx_calls_fortran` — C++ primary calling Fortran via `BIND(C)` (clang++/g++ links, Fortran runtime injected)
  - `29_cxx_modules` — C++20 named modules with a module interface unit (`.cppm`) and consumer (`.cpp`)

### Fixed

- **LLVM object suffix on Windows**: `LlvmToolchain` now correctly produces `.obj` files on Windows (COFF convention) instead of `.o`. Previously the Unix base class suffix was used even when targeting `x86_64-pc-windows-msvc`.

## [0.8.4] - 2026-03-19

### Added

- **`-C/--directory` option**: Like `make`, `cmake`, and `ninja`, pcons now supports `-C DIR` to change to a directory before doing anything else. The `-C` short flag previously used for `--reconfigure` has been removed; use `--reconfigure` instead.

### Fixed

- **`pcons init` template**: The generated template now uses the public API (`Generator`, `Project`, `find_c_toolchain`) matching the style of all examples, instead of internal imports (`NinjaGenerator`, `Configure`) and unnecessary boilerplate.

## [0.8.3] - 2026-03-14

### Fixed

- **`$ORIGIN` in linker flags**: Literal `$` in link flags (e.g., `-Wl,-rpath,$ORIGIN`) was silently interpreted as a pcons variable, producing broken output. Now raises a clear error with a hint to use `$$` for literal dollar signs. The ninja generator also properly escapes literal `$` as `\$$` so it survives both ninja and shell expansion.

- **Silent error swallowing**: Narrowed overly-broad exception handlers in module loading, CLI variable parsing, and config cache loading to avoid hiding real errors.

### Added

- **`--debug=configure` tracing**: All configure checks (`check_header`, `check_flag`, `try_compile`, etc.) now log detailed trace output including the command run, exit codes, compiler errors, caller file:line, and source code previews. When active, check source files are preserved in `build/.configure-checks/` for inspection.

- **`--debug=help`**: Lists available debug subsystems with descriptions. Unknown subsystem names now produce an error instead of being silently ignored.

- **`check_header()` gains `defines` and `extra_flags` parameters**: Allows specifying preprocessor defines needed to include a header, e.g., `check_header("ucontext.h", defines=["_XOPEN_SOURCE"])` for headers that require feature macros.

## [0.8.2] - 2026-03-13

### Added

- **`ToolChecks.try_compile()` public method**: Compile arbitrary source code snippets to probe for compiler features, struct members, intrinsics, etc. Handles compiler lookup and result caching automatically, matching the pattern of `check_header()` and `check_flag()`. Previously this required reaching for private `_try_compile()` and `_get_compiler()` methods.

## [0.8.1] - 2026-03-13

### Added

- **`configure_file()` for template-based config headers**: CMake-style template substitution with `@VAR@` replacement and `#cmakedefine` / `#cmakedefine01` directives. Generates config headers from `.in` templates during the build description phase.
  - New example `24_configure_file` demonstrating usage

- **Automatic install_name (macOS) and SONAME (Linux) for shared libraries**: Unix toolchains now automatically set `-Wl,-install_name,@rpath/<name>` on macOS and `-Wl,-soname,<name>` on Linux when building shared libraries. Override with `target.set_option("install_name", value)` or disable with `target.set_option("install_name", "")`.

- **Generic `target.set_option()` / `target.get_option()` API**: Targets now support arbitrary key-value metadata via `set_option(key, value)` and `get_option(key, default)`. This provides a clean extension point for toolchain-specific options without adding domain-specific properties to the core Target class.

- **`Toolchain.get_link_flags_for_target()` hook**: Toolchains can now inject target-specific link flags (e.g., install_name, SONAME) during build context creation. The hook receives the target, output filename, and existing flags.

- **Auto-generated toolchain and builder documentation**: `docs/toolchains.md` and `docs/builders.md` are now auto-generated from registered toolchains and builders.

### Fixed

- **Object file name collisions for same-basename sources**: Sources sharing a basename (e.g., `foo.c` and `foo.cpp`) no longer produce conflicting object files. Object filenames now include the source extension (`foo.c.o`, `foo.cpp.o`) and mirror the source directory structure under `obj.<target>/` (e.g., `src/lib/foo.cpp` → `obj.mylib/src/lib/foo.cpp.o`).

### Changed

- **Improved `Generator()` discoverability**: Better documentation and source organization for generator selection.

## [0.8.0] - 2026-03-13

### Added

- **WASI toolchain**: New `find_wasi_toolchain()` for compiling C/C++ to standalone WebAssembly (`.wasm`) using wasi-sdk. Supports `clang`, `clang++`, `llvm-ar` from wasi-sdk with automatic SDK discovery via `WASI_SDK_PATH` env var or common install locations. Includes `wasmtime` runner integration for executing built `.wasm` files.
  - New example `22_wasm_wasi` demonstrating WASI compilation and execution

- **Emscripten toolchain**: New `find_emscripten_toolchain()` for compiling C/C++ to WebAssembly + JavaScript using Emscripten. Uses `MultiOutputBuilder` for Program targets that produce both `.js` (primary) and `.wasm` (secondary) outputs. Supports Emscripten `-s` settings via `env.link.settings` list.
  - New example `23_wasm_emscripten` demonstrating Emscripten compilation and Node.js execution
  - Automatic SDK discovery via `EMSDK` env var, common install locations, or `emcc` in PATH

- **Multi-output Program support in resolver**: The resolver now generically supports Program builders that produce multiple outputs (e.g., `.js` + `.wasm`). When a toolchain's Program builder is a `MultiOutputBuilder`, secondary output nodes are automatically created and tracked. This is tool-agnostic — it introspects the builder, not the toolchain name.

- **CI testing for WebAssembly toolchains**: New `test-wasm` CI job tests both WASI and Emscripten examples on ubuntu-latest and macos-latest, installing emsdk, wasi-sdk, and wasmtime.

### Changed

- **`TargetPath.index` default changed from `0` to `None`**: This distinguishes "automatic" (`$out` in ninja, expanding to all outputs) from "explicit primary" (`$target_0`, expanding to first output only). Important for multi-output builds where `-o $out` would incorrectly expand to all outputs. `SourcePath.index` similarly changed.

- **CI actions pinned to commit SHAs**: All GitHub Actions in the CI workflow are now pinned to specific commit SHAs instead of version tags, improving supply-chain security.

### Fixed

- **`compile_commands.json` now uses actual compiler command**: Previously hardcoded generic names like `cc`/`c++` instead of reading the actual compiler path (e.g., `emcc`, `/usr/bin/gcc`) from the environment's tool configuration.

## [0.7.4] - 2026-02-23

### Added

- **Auto-generate `compile_commands.json` from build generators**: Ninja, Makefile, and Xcode generators now automatically generate `compile_commands.json` alongside build files for seamless IDE integration. A symlink is also created at the project root for tool discovery. No more manual `CompileCommandsGenerator()` calls needed. Opt out with `generator.generate(project, compile_commands=False)`.

### Fixed

- **`compile_commands.json` symlink on Windows cross-drive paths**: `os.path.relpath()` raises `ValueError` when source and build directories are on different Windows drives. Symlink creation is now skipped gracefully in that case, and also when `build_dir` is the project root (file already in place).

## [0.7.3] - 2026-02-16

### Fixed

- **C++ flags no longer leak to C compilation in mixed-language targets**: When a target contains both `.c` and `.cpp` sources (e.g., `Program("app", env, sources=["main.cpp", "util.c"])`), language-specific flags like `-std=c++20` set on `env.cxx.flags` no longer leak to `.c` file compilation. Previously, `compute_effective_requirements()` merged the primary tool's flags into a shared list applied to all sources. Now per-tool base flags are applied during command expansion where the tool name is correctly determined per-source file.

## [0.7.2] - 2026-02-15

### Added

- **`pcons.contrib.windows.msvcup` module**: Install MSVC compiler and Windows SDK without Visual Studio using [msvcup](https://github.com/marlersoft/msvcup). Ideal for CI environments, lightweight dev setups, or reproducible locked compiler versions.
  - `ensure_msvc()`: Downloads and installs MSVC + Windows SDK, sets up wrapper executables via `msvcup autoenv`
  - Version pinning: Specify exact MSVC and SDK versions for reproducible builds
  - Lock file support: Pin resolved versions for team consistency (`--lock-file`)
  - Manifest update control: `manifest_update` parameter (`"off"`, `"daily"`, `"always"`)
  - Integrates with pcons toolchain detection — msvcup-installed compiler is found automatically

### Changed

- **Dedicated CI job for msvcup testing**: msvcup example tests now run on a separate Windows runner without Visual Studio pre-installed, validating that msvcup can provide the full toolchain independently.
- **Configurable test timeouts**: Example integration tests now support a `timeout` field in `test.toml` for tests that need longer execution time (e.g., downloading toolchains).

### Internal

- Code simplification pass: reduced ~163 lines across 17 files with no functional changes.

## [0.7.1] - 2026-01-31

### Added

- **`$SRCDIR` variable for `env.Command()`**: Generator-agnostic variable for referencing the project source tree root in custom commands. Ninja replaces it with `$topdir`, Makefile replaces it with the absolute project root path. Useful for scripts and config files that live in the source tree: `command="python $SRCDIR/tools/gen.py $SOURCE -o $TARGET"`.
- **`target.depends()` method**: Add implicit dependencies to any target. Files added via `depends()` trigger rebuilds when changed but don't appear in `$in`/`$SOURCE`. Works with `str`, `Path`, `FileNode`, or `Target` arguments. Supports fluent chaining: `app.depends("version.txt", "config.yaml")`.
- **`depends=` parameter on `env.Command()`**: Shorthand for adding implicit dependencies at command creation time: `env.Command(target=..., source=..., command=..., depends=["tools/gen.py"])`.
- **`pcons build` auto-generates before building**: Running `pcons build` now automatically runs `pcons generate` first if needed, so a single command handles the full workflow.

### Changed

- **Project as single authority for node creation**: All `FileNode` objects in production code are now created through `project.node()`, which ensures the same canonical path always returns the same object. This eliminates duplicate-node bugs where metadata (like `_build_info`) was split across separate objects for the same file. The `_sync_output_nodes_to_project()` workaround has been removed.

### Fixed

- **Post-build `$out` expansion in ninja**: `$out` and `$in` in post-build commands are now left as literal ninja variables instead of being pre-expanded to project-root-relative paths. Since ninja runs from the build directory, pre-expanded paths were incorrect.
- **InstallDir child nodes as implicit deps**: Child nodes of `InstallDir` targets now appear as implicit dependencies (after `|` in ninja) instead of explicit inputs. This prevents them from polluting `$in`, which `copytree` expects to contain only the source directory.
- **Install directory deps and node deduplication for ninja paths**: Fixed ninja path generation for install directory dependencies and node deduplication.
- **`create_pkg` Install target name collisions**: Install targets created by `create_pkg()` now use unique names derived from the package name (e.g., `pkg_payload_MyApp` instead of `install_payload`), eliminating rename warnings when `create_pkg` is called multiple times.

## [0.7.0] - 2026-01-30

### Added

- **`pcons info --targets`**: New CLI option to list all build targets grouped by type. Shows aliases first, then targets organized by type (program, shared_library, etc.) with their output paths.
- **Auto-detect directory sources in Install builder**: `project.Install()` now automatically detects when a source is a directory (by checking the node graph for child nodes) and uses `copytreecmd` with depfile/stamp tracking instead of `copycmd`. This fixes `IsADirectoryError` when passing bundle directories through Install (e.g., from `create_pkg` sources).

### Changed

- **`Generator.generate()` no longer takes `output_dir` parameter**: The generator always uses `project.build_dir` as the output directory. Callers that were passing `output_dir` should remove the argument.
- **Improved `build_dir` prefix warning**: `normalize_target_path()` now provides clearer warnings when target paths start with the build directory name, explaining the double-prefix issue and suggesting the correct path. Accepts an optional `target_name` for better diagnostics.

### Fixed

- **Install directory detection**: Fixed `_has_child_nodes` failing to detect directory sources. Source paths passed as `project.build_dir / subdir / ...` include the build_dir prefix (e.g., `build/ofx-debug/bundle`), but node paths in `project._nodes` are build-dir-relative (e.g., `ofx-debug/bundle/Contents/...`). The build_dir prefix is now stripped before comparison, fixing both absolute and relative build_dir cases.
- **Graph generators: path-based labels**: Mermaid and DOT graph node labels now show full relative paths (e.g., `obj.floss2/floss-core.o`) instead of just filenames, disambiguating same-named files across targets.
- **Graph generators: directory containment edges**: Install target outputs inside a bundle directory now have edges drawn to that directory node, completing the dependency chain from sources through to installers.

## [0.6.1] - 2026-01-30

### Fixed

- **Alias() now resolves Target references lazily**: `Project.Alias()` no longer eagerly reads `target.output_nodes` at call time. Instead, `AliasNode.targets` is now a property that resolves Target references on access. This fixes aliases for `InstallDir` and other targets whose `output_nodes` are populated during `resolve()` — previously these aliases produced empty no-op phony rules in Ninja.

### Changed

- **`all` target includes every target**: `ninja all` / `make all` now builds every target in the project (commands, installers, archives, etc.), not just programs and libraries. The implicit default (when `project.Default()` is not called) remains programs and libraries only.

### Documentation

- Show version number in docs site heading via mkdocs-macros-plugin
- Clarify Feature Detection docs: separate ToolChecks from Configure
- Add Platform Installers section to user guide

## [0.6.0] - 2026-01-29

### Added

- **Compiler cache wrapping**: New `env.use_compiler_cache()` method wraps compile commands with ccache or sccache.
  - Auto-detects available cache tool (tries sccache, then ccache)
  - Explicit tool selection: `env.use_compiler_cache("ccache")`
  - Only wraps cc/cxx commands, never linker/archiver
  - Warns about ccache + MSVC incompatibility (use sccache instead)

- **Semantic presets**: New `env.apply_preset()` for common flag combinations.
  - `"warnings"`: All warnings + warnings-as-errors (`-Wall -Wextra -Wpedantic -Werror` / `/W4 /WX`)
  - `"sanitize"`: Address + undefined behavior sanitizers
  - `"profile"`: Profiling support (`-pg` / `/PROFILE`)
  - `"lto"`: Link-time optimization (`-flto` / `/GL` + `/LTCG`)
  - `"hardened"`: Security hardening flags (stack protector, FORTIFY_SOURCE, RELRO, etc.)
  - Toolchain-specific: Unix and MSVC each define their own flags

- **Cross-compilation presets**: New `env.apply_cross_preset()` for common cross-compilation targets.
  - `android(ndk, arch, api)`: Android NDK cross-compilation
  - `ios(arch, min_version, sdk)`: iOS cross-compilation
  - `wasm(emsdk)`: WebAssembly via Emscripten
  - `linux_cross(triple, sysroot)`: Generic Linux cross-compilation
  - `CrossPreset` dataclass for custom presets
  - Toolchains handle --target, --sysroot, /MACHINE flags automatically

- **`project.find_package()`**: One-liner to find and use external packages.
  - Searches using FinderChain (PkgConfig → System by default)
  - Returns ImportedTarget for use as dependency or with `env.use()`
  - Caches results for repeated lookups
  - `required=False` for optional dependencies
  - `project.add_package_finder()` to prepend custom finders (Conan, vcpkg)

- **Windows SxS manifest support**: Support for Windows Side-by-Side (SxS) manifests
  - **`.manifest` as source**: Add `.manifest` files to Program/SharedLibrary sources; automatically passed to linker via `/MANIFESTINPUT:`
  - **`pcons.contrib.windows.manifest`**: Helper module for generating manifests:
    - `create_app_manifest()`: Generate application manifests with DPI awareness, visual styles, UAC settings, and assembly dependencies
    - `create_assembly_manifest()`: Generate assembly manifests for private DLL assemblies
  - Works with both MSVC and clang-cl toolchains

- **Platform-specific installer generation**: New `pcons.contrib.installers` package for creating native installers
  - **macOS**: `create_pkg()` for .pkg installers, `create_dmg()` for disk images, `create_component_pkg()` for simple packages
  - **Windows**: `create_msix()` for MSIX packages (requires Windows SDK)
  - Auto-detects bundle vs non-bundle sources for proper macOS component plist handling
  - Signing helpers: `sign_pkg()`, `notarize_cmd()` for macOS code signing

- **CLI `uvx ninja` fallback**: When `ninja` isn't in PATH but `uvx` is available, `pcons build` and `pcons clean` automatically use `uvx ninja`

- **Targets as sources**: Targets can now be used as sources for `Install()`, `Command()`, and other builders. The target's outputs are resolved at build time, enabling auto-generated source files.

- **Test framework `build_targets` support**: Example tests can now specify platform-specific build targets via `build_targets_darwin`, `build_targets_windows`, etc.

### Fixed

- **macOS pkgbuild for non-bundle files**: Component plists are now only generated for .app bundles, fixing pkgbuild errors for CLI tools and libraries

## [0.5.0] - 2026-01-28

### Added

- **Add-on/Plugin module system**: New extensible module system for creating reusable domain-specific add-ons.
  - **Module discovery**: Auto-loads modules from `PCONS_MODULES_PATH`, `~/.pcons/modules/`, and `./pcons_modules/`
  - **`pcons.modules` namespace**: Access loaded modules via `from pcons.modules import mymodule`
  - **`--modules-path` CLI option**: Specify additional module search paths
  - **Module API convention**: Modules can define `__pcons_module__` metadata and `register()` function

- **`pcons.contrib` package**: Built-in helper modules for common tasks:
  - **`pcons.contrib.bundle`**: macOS bundle and flat bundle creation helpers
    - `generate_info_plist()` - Generate Info.plist content
    - `create_macos_bundle()` - Create macOS .bundle structure
    - `create_flat_bundle()` - Create flat directory bundles (Windows/Linux)
    - `get_arch_subdir()` - Get architecture subdirectory names (e.g., "MacOS-x86-64")
  - **`pcons.contrib.platform`**: Platform detection utilities
    - `is_macos()`, `is_linux()`, `is_windows()` - Platform checks
    - `get_shared_lib_extension()`, `format_shared_lib_name()` - Library naming
    - `get_arch()` - Get current architecture

### Documentation

- User guide: Added comprehensive "Add-on Modules" section with examples
- Architecture doc: Added Module System section with implementation details

## [0.4.3] - 2026-01-28

### Added

- **`FlagPair` marker class for explicit flag+argument pairs**: New `FlagPair` class allows users to explicitly mark flag+argument pairs that should be kept together during deduplication, even for custom flags not in the toolchain's `SEPARATED_ARG_FLAGS` list.
  - Usage: `env.cxx.flags.append(FlagPair("-custom-flag", "value"))`
  - Immutable, hashable, and iterable (can be unpacked: `flag, arg = FlagPair(...)`)
  - Exported from top-level `pcons` module

### Fixed

- **Flag pair deduplication for `-include` and similar flags**: Flags like `-include`, `-imacros`, and `-x` that take separate arguments are now properly handled during deduplication. Previously, `-include header1.h -include header2.h` would incorrectly deduplicate to `-include header1.h header2.h`. Added `-include`, `-imacros`, and `-x` to `SEPARATED_ARG_FLAGS` in Unix toolchains.

- **ToolConfig.as_namespace() mutation bug**: The `as_namespace()` method now returns copies of mutable values (lists, dicts) instead of references to the original. This prevents accidental mutation of tool configuration during variable substitution, which was causing flag accumulation bugs.

- **Resolver no longer double-merges flags**: The resolver now uses `extra_flags` and `ldflags` directly instead of merging them with existing tool flags. These values already include base environment flags via `compute_effective_requirements()`, so merging was duplicating flags.

### Documentation

- User guide: Added "Build Script Lifecycle" section explaining the three phases (configure, describe, generate)
- User guide: Clarified when to use `project.node()` vs raw paths
- User guide: Added "Default and Alias Targets" section with examples
- User guide: Added output naming defaults table for libraries and programs
- User guide: Improved environment cloning documentation
- User guide: Added examples for multiple commands and post-build commands

## [0.4.2] - 2026-01-28

### Fixed

- **Flag accumulation bug**: Context flags (includes, defines, compile_flags) were being appended to the shared tool_config, causing flags to accumulate exponentially across multiple source files in a target. Now uses temporary overrides passed via extra_vars to avoid mutating shared state.

- **C++ linker selection**: C++ programs and shared libraries now correctly use the C++ compiler (clang++/g++) as the linker instead of the C compiler (clang/gcc). This ensures proper C++ runtime linkage. The logic is in the toolchain layer (CompileLinkContext) to keep the core tool-agnostic.

- **InstallAs validation**: `InstallAs()` now raises a clear `BuilderError` when passed a list or tuple, directing users to use `Install()` for multiple files. Previously it would silently fail.

### Documentation

- Added practical example for `$$` escaping in subst.py docstring (useful for `$ORIGIN` in rpath)
- User guide: Documented `$$` for literal dollar signs with rpath example
- User guide: Clarified that `Install()` takes a list while `InstallAs()` takes a single source

## [0.4.1] - 2026-01-23

### Added

- **Debug/trace system for build script debugging**: New `--debug=<subsystems>` CLI flag or `PCONS_DEBUG` environment variable enables selective tracing. Available subsystems: `configure`, `resolve`, `generate`, `subst`, `env`, `deps`, `all`.
  - New `pcons/core/debug.py` module with `trace()`, `trace_value()`, `is_enabled()` functions
  - Enhanced `__str__` methods on Target, Environment, FileNode, Project for readable debug output
  - Source location tracking (`defined_at`) shown in debug output
  - Usage: `pcons --debug=resolve,subst` or `PCONS_DEBUG=all pcons`

- **Xcode project generator**: New `-G xcode` option generates native `.xcodeproj` bundles that can be built with `xcodebuild` or opened in Xcode IDE.
  - Supports Program, StaticLibrary, and SharedLibrary targets
  - Maps pcons include dirs, defines, and compile flags to Xcode build settings
  - Handles target dependencies between libraries and executables
  - Generates both Debug and Release configurations
  - Uses `pbxproj` library for robust project file generation

- **Multi-generator build support in CLI**: The `pcons build` command now auto-detects which generator was used and runs the appropriate build tool:
  - `build.ninja` → runs `ninja`
  - `Makefile` → runs `make`
  - `*.xcodeproj` → runs `xcodebuild`

- **Variant support for xcodebuild**: The `--variant` flag is passed to xcodebuild as `-configuration`, mapping variant names to Xcode configurations (e.g., `--variant debug` → `-configuration Debug`).

## [0.4.0] - 2026-01-22

### Changed

- **BREAKING: Typed path markers replace string escaping**: Command templates now use typed `SourcePath()` and `TargetPath()` marker objects instead of string patterns like `$$SOURCE`/`$$TARGET`. This provides type-safe path handling and eliminates fragile string manipulation.
  - All toolchains (GCC, LLVM) migrated to use markers
  - All standalone tools (install, archive, cuda) migrated to use markers
  - Generators convert markers to appropriate syntax: Ninja uses `$in`/`$out`, Makefile uses actual paths
  - Custom tools should now use markers in command templates (see `test_external_tool.py` for example)

- **Unified command expansion path**: Removed the dual mechanism where some tools used string patterns and others used markers. All tools now follow the same flow: markers → resolver → generators.

### Fixed

- **CommandBuilder now stores env in _build_info**: Fixes command expansion for nodes created via `env.cc.Object()` and similar APIs. Previously commands weren't expanded because the resolver couldn't find the environment.

- **Standalone tool commands properly converted**: `_get_standalone_tool_command()` now calls `_relativize_command_tokens()` to convert markers to Ninja variables.

- **Makefile generator handles markers in context overrides**: `_apply_context_overrides()` now properly passes through marker objects instead of trying to do string replacement on them.

### Removed

- **`_convert_command_variables()` from Ninja generator**: String-based `$SOURCE`/`$TARGET` conversion is no longer needed since all tools use typed markers.

## [0.3.0] - 2026-01-21

### Changed

- **BREAKING: Generator-agnostic command templates**: Toolchain command templates now use `$$SOURCE`/`$$TARGET` instead of Ninja-specific `$$in`/`$$out`. Each generator converts to its native syntax:
  - Ninja: `$in`/`$out`
  - Makefile: actual paths
  - Conventions: `$$SOURCE` (single input), `$$SOURCES` (multiple), `$$TARGET` (output), `$$TARGET.d` (depfile)

- **BREAKING: ToolchainContext API changed**: `get_variables()` replaced with `get_env_overrides()`. Values are now set on the environment's tool namespace before command expansion, rather than written as per-build Ninja variables. Return type changed from `dict[str, list[str]]` to `dict[str, object]`.

- **Command expansion moved to resolver**: Commands are now fully expanded at resolution time with all effective requirements baked in. Generators receive pre-expanded commands, simplifying generator implementation.

- **Unified builder/tool architecture**: Install and Archive builders are now implemented as `StandaloneTool` subclasses (`InstallTool`, `ArchiveTool`). Tools provide command templates via `default_vars()`, builders reference them via `command_var`. Enables customization: `env.install.copycmd = ["cp", "$$SOURCE", "$$TARGET"]`.

- **Shell quoting improvements**: Commands stored as token lists until final output. The `subst()` function handles shell-appropriate quoting based on target format (`shell="ninja"` or `shell="bash"`). Paths with spaces properly quoted.

- **Standardized on `$SOURCE`/`$TARGET` in user commands**: User-facing commands (e.g., `env.Command()`) use SCons-style `$SOURCE`/`$TARGET` variables. Generators convert to native syntax.

### Fixed

- **Compile flags no longer passed to linker**: The resolver now correctly separates `extra_flags` (compile-only) from `ldflags` (link-only). Fixes MSVC builds where `/W4` was incorrectly passed to the linker.

- **Windows platform suffixes in UnixToolchain**: `get_program_name()` and `get_shared_library_name()` now detect Windows and return `.exe`/`.dll` suffixes for GCC/MinGW builds.

- **Standalone tool context overrides**: Install and Archive tools now correctly apply context overrides (like `$install.destdir`) even when no Environment is present.

### Removed

- **Dead code cleanup**: Removed ~100 lines of unused code from ninja.py:
  - `_get_env_suffix()` - superseded by command hash-based rule naming
  - `_get_rule_command()` - superseded by pre-expanded commands
  - `_augment_command_with_effective_vars()` - values now baked into commands

### Documentation

- Updated ARCHITECTURE.md to reflect new `get_env_overrides()` pattern
- Updated CLAUDE.md with correct ToolchainContext file location

## [0.2.4] - 2026-01-20

### Added

- **`project.InstallDir()` for recursive directory installation**: Copies entire directory trees with proper incremental rebuild support using ninja's depfile mechanism. Stamp files stored in `build/.stamps/` to keep output directories clean.
  - Usage: `project.InstallDir("dist", src_dir / "assets")` (paths relative to build_dir)
  - New `copytree` command in `pcons.util.commands` with `--depfile` and `--stamp` options
- **`project.Command()` for API consistency**: Wrapper around `env.Command()` for users who prefer the project-centric API.
- **`PathResolver` for consistent path handling**: New centralized path resolution ensures all builders handle output paths consistently:
  - Target (output) paths: relative to `build_dir`
  - Source (input) paths: relative to project root
  - Absolute paths: pass through unchanged
  - Warns when relative path starts with build_dir name (e.g., `"build/foo"`)
- **Rebuild tests in example framework**: New `[[rebuild]]` sections in `test.toml` verify incremental build behavior:
  - `touch`: file to modify before rebuild
  - `expect_no_work`: verify ninja has nothing to do
  - `expect_rebuild` / `expect_no_rebuild`: verify specific targets
- **New example `14_install_dir`**: Demonstrates `InstallDir` for copying directory trees.

### Changed

- **Tarfile/Zipfile output paths now relative to build_dir**: No longer need `build_dir /` prefix. Use `output="file.tar.gz"` instead of `output=build_dir / "file.tar.gz"`.
- **Install/InstallDir destinations relative to build_dir**: Consistent with other builders.

## [0.2.3] - 2026-01-20

### Added

- **Auto-resolve in generators**: Generators now automatically call `project.resolve()` if the project hasn't been resolved yet. Users can still call `resolve()` explicitly (backward compatible), or simply omit it for simpler build scripts.
- **New example `12_env_override`**: Demonstrates using `env.override()` to compile specific source files with different flags (extra defines, include paths).
- **New example `13_subdirs`**: Demonstrates subdirectory builds where each subdir can be built standalone or as part of the parent project.
- **DotGenerator for GraphViz output**: New `DotGenerator` class for dependency graph visualization in DOT format. Use `pcons generate --graph` or import `DotGenerator` directly.
- **`all` phony target in ninja**: Generated ninja files now include an `all` target (standard Make convention). Default target is `all` unless user specifies defaults via `project.Default()`.

### Fixed

- **`env.override()` and `env.clone()` now work correctly with direct builder API**: Previously, nodes created in a cloned/overridden environment were registered with the original environment, causing per-environment compiler flags to be lost. Fixed by:
  - Cloned environments now register with the project
  - `BuilderMethod` instances are rebound to reference the new environment
  - Ninja generator creates per-environment rules for all environments
- **Command target dependencies now shown in graphs**: Both mermaid and dot generators now correctly show dependencies for `env.Command()` targets (previously showed outputs with no edges).

### Changed

- **`03_variants` example improved**: Now uses a Python loop to build both debug and release variants, demonstrating the power of Python for build configuration.
- **Example cleanups**: Removed verbose print statements from `05_multi_library`, `07_conan_example`, and `10_paths_with_spaces` examples.
- **Removed `project.dump_graph()`**: Replaced by `DotGenerator` class for consistency with other generators.

## [0.2.2] - 2026-01-19

### Added

- **Cross-platform command helpers** (`pcons.util.commands`): New module providing `copy` and `concat` commands that handle forward slashes and spaces in paths on all platforms
  - Usage: `python -m pcons.util.commands copy <src> <dest>`
  - Usage: `python -m pcons.util.commands concat <src1> [src2...] <dest>`
  - Used by Install/InstallAs builders and concat example

### Changed

- Install and InstallAs now use `pcons.util.commands copy` instead of platform-specific shell commands
- Concat example (01_concat) now uses `pcons.util.commands concat` for better cross-platform support

## [0.2.1] - 2026-01-19

### Added

- **Relative paths in ninja files**: Generated `build.ninja` files now use relative paths instead of absolute paths
  - New `topdir` variable points from build directory to project root (e.g., `topdir = ..`)
  - Source files use `$topdir/path/to/source.c` format
  - Include paths use `$topdir/` prefix (e.g., `-I$topdir/include`)
  - Build outputs remain relative to build directory
  - Makes ninja files portable and more readable
- **Proper escaping for paths with spaces**: `ToolchainContext.get_variables()` now returns `dict[str, list[str]]` so generators can properly escape each token
  - Ninja generator uses Ninja escaping (`$ ` for spaces) for cross-platform compatibility
  - Makefile generator uses appropriate quoting for Make
  - compile_commands.json uses `shlex.quote()` for POSIX compliance
  - All paths normalized to forward slashes (works on Windows)
- **New example `08_paths_with_spaces`**: Demonstrates building with spaces in directory names, filenames, and define values
- **UnixToolchain base class**: Shared implementation for GCC and LLVM toolchains (source handlers, separated arg flags, variant application, -fPIC handling)
- **BuildInfo TypedDict**: Type-safe dictionary for `node._build_info` with proper typing for tool, command, language, depfile, and context fields
- **Environment.name parameter**: Environments can now have names for more readable ninja rule names

### Changed

- **Per-environment ninja rules**: Each environment now generates its own ninja rules (e.g., `link_sharedcmd_release_abc123`) instead of sharing rules with `_effective` suffix. This fixes `env.Framework()` and other env-specific settings.
- **Test runner uses `ninja -C build`**: Changed from `ninja -f build/build.ninja` to the correct `ninja -C build` invocation per ninja best practices
- Source suffix handling now centralized through toolchain handlers with deprecation warnings for legacy `SOURCE_SUFFIX_MAP` fallback

### Fixed

- **env.Framework() now works correctly**: Framework flags are now properly baked into each environment's rules instead of requiring per-target overrides

### Documentation

- Added CLAUDE.md with project conventions and development guidelines

## [0.2.0] - 2025-01-19

### Added

- **Archive builders**: New `project.Tarfile()` and `project.Zipfile()` methods for creating tar and zip archives
  - Supports all common compression formats: `.tar.gz`, `.tar.bz2`, `.tar.xz`, `.tgz`, `.tar`, `.zip`
  - Compression auto-detected from output extension
  - Cross-platform using Python's built-in `tarfile`/`zipfile` modules
  - Returns `Target` objects that can be passed to `Install()` and other builders

### Changed

- **BREAKING: Renamed default build script from `build.py` to `pcons-build.py`**
  - CLI now looks for `pcons-build.py` by default instead of `build.py`
  - `pcons init` creates `pcons-build.py` instead of `build.py`
  - All examples updated to use `pcons-build.py`
  - Use `-b build.py` flag to run legacy scripts

- **BREAKING: `env.Command()` signature changed**: Now uses keyword-only arguments and returns `Target` instead of `list[FileNode]`
  - Old: `env.Command("output.txt", "input.txt", "cmd")`
  - New: `env.Command(target="output.txt", source="input.txt", command="cmd")`
  - Access output nodes via `target.output_nodes` instead of indexing the result
  - Optional `name` parameter for explicit target naming

- Merged `tests/examples/` into `examples/` - examples now serve as both tests and user documentation
- Example tests now verify both invocation methods: `python pcons-build.py` and `python -m pcons`

### Fixed

- Windows `Install` command now works correctly (uses `cmd /c copy` instead of bare `copy`)

### Documentation

- Added "All Build Outputs Are Targets" section to ARCHITECTURE.md documenting the design principle
- Added archive builders documentation to user guide
- New `07_archive_install` example demonstrating Tarfile builders and Install targets

## [0.1.4] - 2025-01-18

### Added

- **Multi-architecture build support**: New `env.set_target_arch()` method for building for different CPU architectures
  - macOS: Uses `-arch` flags for arm64/x86_64 builds, enabling universal binary creation
  - Windows MSVC: Uses `/MACHINE:` linker flags for x64/x86/arm64/arm64ec
  - Windows Clang-CL: Uses `--target` compiler flags plus `/MACHINE:` linker flags
- **macOS universal binary helper**: New `create_universal_binary()` function in `pcons.util.macos` combines architecture-specific binaries using `lipo`
- **`env.Command()` builder**: Run arbitrary shell commands with automatic variable substitution (`$SOURCE`, `$TARGET`, `$SOURCES`, `$TARGETS`, `${SOURCES[n]}`, `${TARGETS[n]}`)
- **macOS Framework linking**: New `env.Framework()` method and `-framework`/`-F` flag support in GCC/LLVM toolchains
- **`pairwise()` substitution function**: For flags that need interleaved prefix/value pairs (e.g., `-framework Foundation -framework Metal`)

### Changed

- **Build scripts run in-process**: CLI now uses `exec()` instead of subprocess, enabling access to `Project.build_dir` after script execution. This fixes issues where build scripts modify the build directory (e.g., `build_dir = PCONS_BUILD_DIR / variant`)
- **Toolchain-aware flag deduplication**: Flag merging now correctly handles flags with separate arguments (like `-F path`, `-framework Name`). Each toolchain defines its own separated-argument flags via `get_separated_arg_flags()`

### Fixed

- Flag deduplication no longer incorrectly merges `-F foo -F bar` into `-F foo bar`
- CLI `pcons` command now uses the actual build directory from the Project, not just the initial `PCONS_BUILD_DIR`

## [0.1.3] - 2025-01-18

### Added

- **Multi-toolchain support**: Environments can now have multiple toolchains for mixed-language builds (e.g., C++ with CUDA)
- **Clang-CL toolchain**: MSVC-compatible Clang driver for Windows with platform-aware defaults
- **AuxiliaryInputHandler**: New mechanism for files passed directly to downstream tools (e.g., `.def` files to linker)
- **Windows resource compiler**: MSVC toolchain now supports `.rc` files compiled to `.res`
- **Assembly support**: Added `.s`, `.S` (GCC/LLVM) and `.asm` (MASM) source file handling
- **Metal shader support**: Added `.metal` file compilation on macOS
- **User Guide**: Comprehensive documentation covering all pcons features

### Changed

- `find_c_toolchain()` now uses platform-aware defaults: prefers clang-cl/msvc on Windows, llvm/gcc on Unix
- Toolchains now provide `get_archiver_tool_name()` for correct archiver selection (MSVC uses `lib`, others use `ar`)

### Fixed

- Cross-platform support for C examples (02-06) now working on Windows with MSVC
- Concat example (01) now works on Windows using `cmd /c type`

### Infrastructure

- CI now runs MSVC tests on Windows
- Release workflow waits for CI to pass before publishing

## [0.1.2] - 2025-01-17

Initial public release with Ninja generator, GCC/LLVM/MSVC toolchains, and Conan integration.

[Unreleased]: https://github.com/DarkStarSystems/pcons/compare/v0.34.0...HEAD
[0.34.0]: https://github.com/DarkStarSystems/pcons/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/DarkStarSystems/pcons/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/DarkStarSystems/pcons/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/DarkStarSystems/pcons/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/DarkStarSystems/pcons/compare/v0.29.1...v0.30.0
[0.29.1]: https://github.com/DarkStarSystems/pcons/compare/v0.29.0...v0.29.1
[0.29.0]: https://github.com/DarkStarSystems/pcons/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/DarkStarSystems/pcons/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/DarkStarSystems/pcons/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/DarkStarSystems/pcons/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/DarkStarSystems/pcons/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/DarkStarSystems/pcons/compare/v0.23.1...v0.24.0
[0.23.1]: https://github.com/DarkStarSystems/pcons/compare/v0.23.0...v0.23.1
[0.23.0]: https://github.com/DarkStarSystems/pcons/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/DarkStarSystems/pcons/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/DarkStarSystems/pcons/compare/v0.20.1...v0.21.0
[0.20.1]: https://github.com/DarkStarSystems/pcons/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/DarkStarSystems/pcons/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/DarkStarSystems/pcons/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/DarkStarSystems/pcons/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/DarkStarSystems/pcons/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/DarkStarSystems/pcons/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/DarkStarSystems/pcons/compare/v0.14.1...v0.15.0
[0.14.1]: https://github.com/DarkStarSystems/pcons/compare/v0.14.0...v0.14.1
[0.14.0]: https://github.com/DarkStarSystems/pcons/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/DarkStarSystems/pcons/compare/v0.12.1...v0.13.0
[0.12.1]: https://github.com/DarkStarSystems/pcons/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/DarkStarSystems/pcons/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/DarkStarSystems/pcons/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/DarkStarSystems/pcons/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/DarkStarSystems/pcons/compare/v0.8.4...v0.9.0
[0.8.4]: https://github.com/DarkStarSystems/pcons/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/DarkStarSystems/pcons/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/DarkStarSystems/pcons/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/DarkStarSystems/pcons/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/DarkStarSystems/pcons/compare/v0.7.4...v0.8.0
[0.7.4]: https://github.com/DarkStarSystems/pcons/compare/v0.7.3...v0.7.4
[0.7.3]: https://github.com/DarkStarSystems/pcons/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/DarkStarSystems/pcons/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/DarkStarSystems/pcons/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/DarkStarSystems/pcons/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/DarkStarSystems/pcons/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/DarkStarSystems/pcons/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/DarkStarSystems/pcons/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/DarkStarSystems/pcons/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/DarkStarSystems/pcons/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/DarkStarSystems/pcons/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/DarkStarSystems/pcons/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/DarkStarSystems/pcons/compare/v0.2.4...v0.3.0
[0.2.4]: https://github.com/DarkStarSystems/pcons/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/DarkStarSystems/pcons/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/DarkStarSystems/pcons/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/DarkStarSystems/pcons/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/DarkStarSystems/pcons/compare/v0.1.4...v0.2.0
[0.1.4]: https://github.com/DarkStarSystems/pcons/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/DarkStarSystems/pcons/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/DarkStarSystems/pcons/releases/tag/v0.1.2
