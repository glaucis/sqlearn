---
type: spec
tags: [bazel, cmake, build-system, inventory, migration, testing, wheel, toolchain]
summary: "Archived inventory, read at commit 35559d3, of the CMake/uv/just build, validation modules, tests, invariants and Bazel 9.3.3 research that informed the move to Bazel, with proposed fates for each piece."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/questions/archived/before-phase-4.md, docs/questions/archived/bazel-prototype.md, docs/architecture/testing.md, docs/architecture/setup.md, docs/architecture/stores.md, docs/architecture/validation.md, docs/architecture/workflow.md, docs/architecture/layout.md, docs/architecture/overview.md, docs/architecture/python-versions.md]
mdindex: [type=d4f02e, tags=69ad7a, summary=a6d19c, related=30bdf2, qmd=f6008b]
qmd: {metadata: {type: spec, tags: [bazel, cmake, build-system, inventory, migration, testing, wheel, toolchain], archived: true}}
---
# The move to Bazel: the inventory

Status: built. The move it was read for is done (parts 1 to 8, the cut-over
built 2026-12-07 to 2026-12-08 and merged 2026-12-08); every property of §5
has its test or its retirement in the index plan
(`docs/plans/archived/2026-12-03-bazel.md`, "Inventory §5, line by line" and
"Properties retired"). Archived as built.

Read on 2026-12-03 at commit `35559d3` by three research agents, for the spec
[the move to Bazel](bazel.md). Nothing was run: no build, no test, no benchmark.
Everything is read from the repository's files and, for §8, from the pages it
names. The fates are proposals, not rulings. A part's plan re-checks what it
uses before it relies on it. Where a sentence says "I", the research agent that
wrote it speaks.

## 1. The build today

Read from `main` at `35559d3`. Abbreviations: `CM` = `engine/CMakeLists.txt`;
`cmake/x` = `engine/cmake/x.cmake`; `<wb>` = the wheel's build folder
`build/<cache tag>`; `<pb>` = `engine/build/<preset>`. Nothing was run;
everything is read from files. Not opened: the `tests/engine/*.py` files and the
Python benchmark scripts.

After its first mention a file of `engine/cmake/` is named by its bare name:
`groups:85` is `engine/cmake/groups.cmake`, line 85.

### 1.1 Targets

**Groups** (`sq_add_group`, `cmake/groups:158-230`): static library `sq_<name>`
from `engine/src/<name>/`, one Catch2 + RapidCheck program `test_<name>`, CTest
label `<name>`, timeout 300 s (`groups:85`), stable link via `ZERO_AR_DATE=1` on
macOS (`groups:48-55`). In the wheel every object joins `_duckdb` through
`$<TARGET_OBJECTS>` (`CM:240-242`).

| Group | CM | Sources | DEPENDS | Tests | Conditions | Claims |
| --- | --- | --- | --- | --- | --- | --- |
| core | 287-291 | error, parse_version, version | none | test_version, test_parse_version, test_error | generated `build_identity.hpp` on version.cpp's include path alone (`CM:91-114`, 448) | none |
| raw | 295-356 | buffer, demangle, fd_writer, fixed_text, images; signal_stack (POSIX) or stack_walk_windows; blas.cpp (SQ_BLAS); lapack.cpp (SQ_LAPACK) | core | test_borrowed, test_buffer, test_demangle, test_signal_safe; test_blas; test_lapack; test_hardening_modes (libc++ only, links `sq_hardening_modes`) | no `-Wunsafe-buffer-usage`; links `sq_blas` PUBLIC (345), psapi on Windows (355) | BENCH buffer, hardening (libc++) |
| crash | 363-409 | report_directory, handler or handler_windows | core raw, cpptrace PUBLIC (398) | test_report_directory, test_handler or test_handler_windows; none under tysan; ARGS `~[signals]` under tsan, `~[dies]` under MSVC ASan | `SQ_CRASH_TEST_HOOKS` in presets only (401-403); `SQ_COVERAGE` on test_crash in coverage (407-409) | none |
| gram | 415-423 | moments | core raw | test_moments | SQ_BLAS: macOS and Linux (124-140) | VALIDATION validate_gram |
| linalg | 430-447 | matrix, eigh, cholesky, solve | core raw | test_eigh, test_cholesky, test_solve | SQ_LAPACK = SQ_BLAS (148); `SQ_LINALG_VARIANTS` on sq_raw and sq_linalg in presets only (443-446) | VALIDATION validate_linalg, BENCH linalg |

No group uses DATA or PYTHON_TESTS today. The manifest `<build>/sq_groups.json`
(`groups:115-123`) also names the shared directories `engine/src/bindings` and
`engine/extension`.

**Other targets**

- **`sq_blas`** (`cmake/blas:50-120`): INTERFACE; `-framework Accelerate` on
  macOS; on Linux an `ExternalProject` build of OpenBLAS (`sq_openblas_build`)
  giving `<build>/third_party/openblas/lib/libopenblas.a`, plus `m`.
- **Extension** (`engine/extension/CMakeLists.txt:12-53`): DuckDB's
  `build_static_extension(sqlearn src/sqlearn_extension.cpp)`, plus
  `gram_function.cpp` (`SQ_GRAM`) and `linalg_functions.cpp` (`SQ_LINALG`).
  C++23, hidden symbols, DuckDB's include directories re-declared SYSTEM
  (43-45), our warnings and flavour. Loaded through `DUCKDB_EXTENSION_CONFIGS` →
  `sqlearn_config.cmake:7-11` (`LOAD_TESTS`, `EXTENSION_VERSION` = sqlearn's
  version). No loadable `.duckdb_extension`.
- **Module `_duckdb`**: duckdb-python's
  `nanobind_add_module(_duckdb STABLE_ABI …)`
  (`engine/duckdb-python/CMakeLists.txt:204`) via
  `add_subdirectory(duckdb-python)` (`CM:183`). `LINK_EXTENSIONS` must hold
  `sqlearn` (`CM:168-176`). Added by us: flavour link options (188), Linux
  static libstdc++/libgcc with `--exclude-libs` (192-204), linker map
  `<wb>/_duckdb.map` (214-221), SYSTEM on their targets (226-234), cpptrace
  (249), sq_blas and `--exclude-libs,libopenblas.a` (347-350).
- **Bindings**: OBJECT library `sq_bindings` (module.cpp, connection.cpp)
  against `_duckdb_dependencies` (`NB_DOMAIN=duckdb`), into `_duckdb`
  (`CM:458-471`); `sqlearn._native` is a second module in the same binary
  (`src/sqlearn/_native.py`).
- **DuckDB's Python packages**: `duckdb/`, `adbc_driver_duckdb/`,
  `_duckdb-stubs/` installed, with generated `_version.py` and `_build_info.py`
  (`cmake/duckdb_package:53-82`).
- **SQL tests** (`engine/sqllogic/CMakeLists.txt`): DuckDB's own tree with
  `BUILD_UNITTESTS`, `SKIP_EXTENSIONS parquet;json;icu`,
  `STATICALLY_LINK_EXTENSIONS core_functions;sqlearn` (15-39). Our objects go
  into the extension's archive as OBJECT libraries: sq_core, sq_raw_blas,
  sq_gram, sq_raw_lapack, sq_linalg (89-124), so only two files of raw and no
  crash. An empty `atomic` target stands in for libatomic on Linux (69-71). One
  CTest `sqllogic`, label `sql`: `unittest --test-dir engine/extension
  --temp-dir-root … --require sqlearn "test/sql/*"`, failing on "No tests ran"
  (149-159). Seven `.test` files, globbed (`cmake/sql_tests`).
- **Must-not-compile** (`engine/tests/CMakeLists.txt:9-62`): conversion,
  fallthrough, and on Clang buffer, dangling. Each is an OBJECT
  `EXCLUDE_FROM_ALL` target plus a control with one `-Wno-…`; the test is
  `cmake --build --target`, `WILL_FAIL`, `RESOURCE_LOCK sq_build_directory`.
- **Must-not-pass-tidy**: two files, no CMake target, excluded from the tidy
  database (`validation/_tidy.py:43-56`).
- **Canaries** (`cmake/hardening:360-381`, `tests/CMakeLists.txt:66-99`): dev →
  asan, ubsan, and lsan with the locked LLVM; tsan, lsan, tysan one each; MSVC
  debug → `canary_msvc_leak`; also in sqllogic-sanitize
  (`sqllogic/CMakeLists.txt:162-168`). The test is
  `cmake -P canary/expect_finding.cmake`.
- **tysan hook** (`tests/CMakeLists.txt:107-130`, `hardening:208-210, 425-427`):
  SHARED `sq_tysan_hook` linked into every program of the tysan flavour on
  macOS; tests `tysan_hook.exceptions` and `tysan_hook.needed` (an UNHOOKED
  program through `expect_gap.cmake`).
- **Fuzz** (`engine/fuzz/CMakeLists.txt`): parse_version; moments (SQ_BLAS);
  linalg (SQ_LAPACK). `fuzz_<t>` with `-fsanitize=fuzzer` in the fuzzing preset
  only; elsewhere OBJECT `sq_fuzz_<t>` so the source cannot rot. `replay_<t>` in
  every preset, each globbed corpus file an argument and a REQUIRED_FILE, labels
  core, gram, linalg.
- **Bench** (`engine/bench/CMakeLists.txt`): `sq_hardening_modes` (three files,
  each setting its own `_LIBCPP_HARDENING_MODE`; the flavour's define is
  stripped from the directory and the target, 25-41) in every flavour on libc++.
  In release and profile only: `sq_nanobench` (INTERFACE), `bench_buffer`,
  `bench_hardening`, `bench_linalg`.
- **Headers alone** (`cmake/headers_alone`): one generated unit per `.hpp` in
  `<build>/headers_alone/`. Presets: `sq_headers_alone` (on demand); llvm-dev
  adds `sq_headers_alone_bindings`, reading `.venv/bin/python` for Python's and
  nanobind's include paths (42-101). In the wheel `sq_headers_alone_bindings` is
  part of the default build (123-127).

### 1.2 Presets and flavours

`engine/CMakePresets.json`; base: Ninja, `<pb>`, `SQ_ENGINE_ONLY=ON`,
`SQ_BUILD_TESTS=ON` (5-14). "LLVM" is `cmake/toolchain-llvm` (locked clang
23.1.6; on macOS its own libc++ by `-L` and rpath, SDK from `xcrun`). On Linux
every build takes that toolchain (`cmake/tools:60-78`).

| Preset | macOS compiler | Flavour | Used by |
| --- | --- | --- | --- |
| dev | Apple clang | ASan + UBSan, -O1 | default `preset=` (`justfile:116`); `test local engine`, `sanitize` (`just/test.just:135`); Windows proof |
| debug | Apple clang | -O0 | Windows proof (`validation/_places.py:131`), by hand |
| release | Apple clang | wheel's flags | leaks (`just/slow.just:8`), bench (`just/bench.just:64-78`), `scan.yml:40`, Linux and Windows proof, tidy's bench commands |
| profile | Apple clang | release, -g, frame pointers | `profile=yes bench` |
| llvm-dev | LLVM | dev, leak check, `SQ_HEADERS_ALONE_BINDINGS` | headers (`just/parts.just:59-63`), tidy, iwyu, layering (`validation/_layering.py:50`), `.clangd` |
| tsan | Apple clang | TSan | sanitize |
| lsan, tysan | LLVM | LSan; TySan | sanitize (tysan macOS only) |
| fuzzing | LLVM | ASan + UBSan + fuzzer-no-link | `test local fuzz` |
| coverage | LLVM | -O0, source-based coverage | `test local coverage` (95 % line gate, `validation/_coverage.py:36`) |
| mutate | LLVM | -O0, Mull plugin, no ccache | `test local mutate` (test_core, test_raw; `validation/_mutate.py:34`) |
| sqllogic | Apple clang | release, `SQ_SQLLOGIC`, macOS target 27.0 | `test local sql` |
| sqllogic-sanitize | LLVM | dev flavour, Release, sanitizers on DuckDB too | sanitize, macOS only |
| none (wheel) | Apple clang | release (`hardening:17-22`) | `uv sync`, `uv build` |
| wheel override | LLVM | coverage, `build/coverage-<tag>` | sweep's audit, `SQLEARN_AUDIT_COVERAGE` (`pyproject.toml:157-162`) |

### 1.3 Flags, verbatim

- **Language** (`groups:11-23`): C++23, no extensions, `-fvisibility=hidden`,
  inlines hidden, PIC, include root `engine/src`.
  `CMAKE_CXX_SCAN_FOR_MODULES OFF` on Clang (`CM:36-38`).
- **Warnings** (`cmake/warnings:8-21, 52-53, 75`): `-Wall -Wextra -Wconversion
  -Wsign-conversion -Wshadow -Wold-style-cast -Wnon-virtual-dtor
  -Wimplicit-fallthrough -Wswitch-enum -Wdouble-promotion -Werror`; Clang adds
  `-Wdocumentation -Wthread-safety`, `-Wlifetime-safety` when a compile check
  accepts it, and `-Wunsafe-buffer-usage` everywhere but raw.
- **Floating point** (`warnings:84`): `-ffp-contract=off`; never `-ffast-math`.
- **MSVC** (`warnings:32-49, 88`): `/W4 /w44242 /w44254 /w44365 /w44388 /w44061
  /w44062 /w44265 /w45204 /permissive- /utf-8 /Zc:__cplusplus /WX`,
  `/fp:precise`.
- **Debug flavours** (`hardening:156`):
  `-O1 -g -fno-omit-frame-pointer -ftrivial-auto-var-init=pattern`, then
  `-fno-sanitize-recover=all` with dev `-fsanitize=address,undefined`; tsan
  `=thread`; lsan `=leak`; tysan `=type`; fuzzing
  `=address,undefined,fuzzer-no-link` (179-220).
- **Test environment**: `ASAN_OPTIONS=detect_leaks=1` (dev on non-Apple Clang),
  `TSAN_OPTIONS=halt_on_error=1`, `TYSAN_OPTIONS=halt_on_error=1`, prepended so
  the user's win (330-349).
- **coverage** (225-233): `-O0 -g -ftrivial-auto-var-init=pattern
  -fprofile-instr-generate -fcoverage-mapping`; link `-fprofile-instr-generate`.
- **mutate** (256-264): `-O0 -g -grecord-command-line
  -ftrivial-auto-var-init=pattern -fpass-plugin=<mull>
  -DSQ_MULL_CONFIG_SHA256=<digest of mull.yml>`.
- **debug** (267): `-O0 -g -ftrivial-auto-var-init=pattern`.
- **release** (273-280): `-O2 -gline-tables-only -ftrivial-auto-var-init=zero`,
  `-mcpu=apple-m1` on Apple arm64 (33-36), then
  `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 -fstack-protector-strong`,
  `-fstack-clash-protection` where a compile check accepts it,
  `-mbranch-protection=standard` on arm64 (56-79). No LTO.
- **profile** (283-291): release with `-g -fno-omit-frame-pointer` in place of
  line tables.
- **Standard library**:
  `_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE` everywhere but
  release and profile, which take `…_FAST` (28-29); on libstdc++
  `_GLIBCXX_ASSERTIONS` for every flavour (306-314); MSVC
  `_MSVC_STL_HARDENING=1` (146).
- **Linux**: `-ffunction-sections` on ours (414-416).
- **Per target or file**: `-fno-sanitize=type` on cpptrace under tysan
  (`cmake/cpptrace:57-59`); MSVC `/wd4702` on test programs,
  `NOMINMAX WIN32_LEAN_AND_MEAN`,
  `_SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING` on bindings
  (`CM:465-470`).
- **Third-party code**: CMake's defaults and their own flags. In presets the
  sanitizers and the hardening define reach everything (`sq_flavor_everywhere`,
  `hardening:434-438`). In the wheel DuckDB gets none of ours;
  `sq_flavor_levels_only` (391-401) strips `-O`/`-g` from the build-type
  defaults for our directories only, keeping `-DNDEBUG`. OpenBLAS: Release,
  compiler defaults, its own contraction (`blas:44-49`).
- **ccache**: launcher with `CCACHE_COMPILERCHECK` (`%compiler% --version`, or a
  hash of conda's package list for the locked clang), off in mutate
  (`cmake/ccache`).

### 1.4 Third-party code

| Library | From | Pin | Built | Where |
| --- | --- | --- | --- | --- |
| DuckDB 2.0.1 | nested submodule `engine/duckdb-python/external/duckdb` | `8d78114e` (`cmake/pins:5-6`) | its CMake, three ways: module, sqllogic, sqllogic-sanitize; extensions core_functions, json, parquet, icu; jemalloc on Linux only | all |
| duckdb-python | submodule `engine/duckdb-python` | `de8eed7` | `add_subdirectory` | wheel only |
| nanobind 3.1.0, numpy 2.5.4 headers, scikit-build-core 1.1.2, setuptools-scm 10.3.4 | PyPI build requirements (`pyproject.toml:8-13, 82-87`) | exact | nanobind compiled by duckdb-python from site-packages | wheel; lint group for stubs and tidy |
| cpptrace 1.0.4 | submodule `engine/third_party/cpptrace` | `3db8da8` | `add_subdirectory`; libdl symbols, libunwind on macOS, dbghelp on Windows; configure fails if libdwarf or zstd appears (`cmake/cpptrace:44-50`) | wheel and presets |
| Catch2 3.16.1 | submodule | `0809213` | `add_subdirectory`, SYSTEM (`CM:254-258`) | presets |
| RapidCheck | submodule | `2c3c436` | own CMake, extras off; Catch header via `sq_rapidcheck_catch` (`CM:266-278`) | presets |
| nanobench 4.6.0 | submodule | `b709728` | header only | release, profile |
| OpenBLAS 0.3.34 with its C LAPACK | submodule | `e016600` | ExternalProject: static, `DYNAMIC_ARCH`, `TARGET` PRESCOTT or ARMV8, `USE_THREAD=0`, `USE_LOCKING`, `NUM_THREADS=256`, `NOFORTRAN`, `C_LAPACK`, no LAPACKE (`blas:98-106`) | Linux |
| Accelerate | system framework | Xcode 27B52 (`tools/expected.toml:8`) | none | macOS |
| libstdc++, libgcc 16.2.0, glibc 2.28 start files | the pixi lock | lock | linked statically into the module | Linux |
| LLVM 23.1.6 (clang, clang-tools, llvm-tools, compiler-rt, lld, libcxx-devel on macOS), iwyu 0.27, cmake 4.5.1, ninja 1.13.2, ccache 4.14.3, actionlint, zizmor, commitlint | `tools/pixi.toml:9-32`, `tools/pixi.lock` | `==` | `bash tools/fetch.sh` into `tools/.pixi`, links in `tools/bin` | macOS arm64, Linux x64 and arm64 |
| pixi, gitleaks | `tools/checksums.txt` | SHA-256 | curl in `fetch.sh` | same |
| Mull 0.39.1 | GitHub release, sha256 (`just/fetch.just:28-31`) | version | download into `engine/build/mull/0.39.1` | macOS |
| manylinux_2_28 images | `tools/images.txt` | digest | docker pull | Linux wheel |
| MathJax 4.1.3 | npm tarballs, sha512 (`just/fetch.just:24-26`) | version | curl | docs |
| Boost | none yet (Phase 3b plans Boost.Math) | | | |

All seven submodules are checked for commit and local edits at configure
(`pins:74-92`); each pin is duplicated in `pins.cmake`.

### 1.5 The wheel

1. **Entry.** `uv sync --locked` builds sqlearn in the project environment
   without isolation (`pyproject.toml:99`) as an editable install with
   scikit-build-core's redirecting hook (`validation/_groups.py:76`);
   `uv build --wheel --no-config` builds isolated (`just/build.just:142`). uv's
   cache keys include `engine/.compiler-stamp`, written by `_compiler-stamp`
   before every task (`pyproject.toml:105-119`, `just/setup.just:66-99`).
2. **Backend.** `scikit_build_core.build`, source `engine`, build folder
   `build/{cache_tag}`, `wheel.py-api = "cp312"`,
   `wheel.packages = ["src/sqlearn"]`, defines `BUILD_EXTENSIONS` and
   `LINK_EXTENSIONS`, `CMAKE_OSX_DEPLOYMENT_TARGET=27.0` on darwin, which also
   tags the wheel `macosx_27_0` (`pyproject.toml:121-149`).
3. **Version.** setuptools-scm through `[[tool.dynamic-metadata]]` (165-169) →
   `SKBUILD_PROJECT_VERSION_FULL` → `SQ_SQLEARN_VERSION` (`CM:73-77`) →
   `build_identity.hpp` and the extension's version. No `sqlearn/_version.py`:
   `__version__` is `importlib.metadata` (`src/sqlearn/__init__.py:27`).
4. **Generated in `<wb>`.** `generated/build_identity.hpp`,
   `duckdb-package/_version.py` and `_build_info.py`, `sq_groups.json`,
   `headers_alone/**`, `_duckdb.map`, `compile_commands.json`, on Linux
   `third_party/openblas/`. The stubs `src/sqlearn/_native.pyi` are committed,
   written by `nanobind.stubgen` from the installed module
   (`just/build.just:89-96`) and compared by `check local stubs`
   (`just/check.just:135-146`).
5. **Linux differences.** The wheel is compiled on the runner by the locked
   Clang against the lock's glibc 2.28, with no container. Then
   `validation/_manylinux.py` runs
   `auditwheel repair --plat manylinux_2_28_<arch>` inside the pinned image
   (409-415), reads symbols with the locked `llvm-readelf` against the glibc
   floor, and tries the wheel on CPython 3.12, 3.13 and 3.14 with
   `--network none` (351) and dependencies taken from `uv.lock`.
6. **Checks afterwards** (`just/build.just:134-156`): `validation/_wheel.py`
   (tags `cp312-abi3`, exactly one `_duckdb`, `abi3audit --strict`, a smoke
   import in a fresh environment); `validation/_licences.py` (reads
   `<wb>/compile_commands.json`, the `_duckdb` link statement in
   `<wb>/build.ninja`, and on Linux `_duckdb.map`, against `THIRD_PARTY.md` and
   `NOTICE`); then `git hash-object` into `dist/.checked`. Release assets take
   `build/*/_duckdb.map` (`wheels.yml:69`).
7. **Other readers of `<wb>`.** `validation/_groups.py` (fingerprints from
   `compile_commands.json`, `ninja -t commands _duckdb`, `ninja -t deps`,
   `sq_groups.json`; lines 441, 461, 617), `validation/_tidy.py:202`,
   `validation/_crash_report.py:41`, `validation/_audit.py:46`.

### 1.6 Platforms

| Piece | macOS arm64 | Linux x64, arm64 | Windows x64, arm64 (staged, #89) |
| --- | --- | --- | --- |
| Compiler | Apple clang; locked LLVM for the tool presets | locked Clang everywhere, libstdc++ | MSVC, Ninja, own ccache zip (`just/tools.just:38`) |
| Flavours | all | all in CMake | dev, debug, release, profile |
| BLAS/LAPACK, gram, linalg, their SQL functions | Accelerate | OpenBLAS | not built |
| `test sql`, `test sanitize` | yes, plus tysan and sqllogic-sanitize | allowed (`systems=macos linux`); sanitize runs dev, tsan, lsan | no |
| leaks, fuzz, mutate, coverage, `check includes`, `fetch mull` | yes | no (`systems=macos`) | no |
| `check analysis`, `headers` | yes | allowed | no |
| Wheel | `macosx_27_0_arm64` | `manylinux_2_28` | built by `wheels.yml`; licences unchecked |
| What GitHub runs (`validation/_places.py:89-140`) | proof: build module; check all; test python engine sql; validate all; build engine docs. slow: sanitize leaks fuzz coverage mutate | proof: build module; check lockfile; `preset=release test engine sanitize python` | proof: test engine on release, debug, dev; test python |

### 1.7 Workflows

| File | Trigger | Jobs and commands | Caches |
| --- | --- | --- | --- |
| `checks.yml` | every push | xcode-27: prepare; `uv sync` of tool groups only; `just check local format lint spelling links lockfile secrets devdata docstrings commits attribution workflows leftovers files deep` (47) | none |
| `run.yml` | by hand, called | one place: prepare, cache-restore, `just runner run` (100), table artifact, Windows dumps, cache-save for `verify` only | both layers, slot = machine |
| `verify.yml` | by hand, called | `just runner matrix` (82) → `run.yml` per machine → `wheels.yml` per place → `clean.yml` | via callees |
| `wheels.yml` | by hand, called | `just build local package deep` (68), `just release assets dist/*.whl build/*/_duckdb.map assets` (69), artifact `release-<place>`; cold sets `CCACHE_DISABLE=1` | slot `wheel`; none when cold |
| `site.yml` | push to main, by hand | Linux: `just check local links`, `just build local site`, Pages upload and deploy, clean | slot `site` |
| `scan.yml` | by hand, called | Linux: CodeQL manual build, `just preset=release build local engine` (40), `CCACHE_DISABLE=1` | none |
| `release.yml` | by hand, on the tag | `just release check-tag`, `check-ref`; verify (everywhere, sweep, cold); scan; `just release check-assets`; `gh release create`; clean | none |
| `weekly.yml` | cron Monday 06:17 | `just runner tools`, `just check local vulnerabilities` | none |
| `clean.yml` | by hand, called | `just clean local caches` (the only job with `actions: write`) | deletes |
| action `prepare` | | setup-uv (no cache), setup-just 1.59.0, `just runner check`, `env`, `tools`, `msvc` on Windows, both submodule updates (22-51) | none |
| action `cache-restore` | | `just runner cache-hash`; restore `duckdb-<place>-<hash>` at `$RUNNER_TEMP/ccache-duckdb` and `sqlearn-<place>-<slot>-<run>-<attempt>` (prefix restore) at `$RUNNER_TEMP/ccache`; `just runner stores env`; `ccache --zero-stats` | keys at 40-50 |
| action `cache-save` | | statistics; `just runner stores trim`, `evict`; save on main after success only (52-61) | same keys |

The cache hash is built from the compiler stamp, LLVM's version, `.gitmodules`,
submodule commits (OpenBLAS left out), the `[tool.scikit-build]` tables and
`CMakePresets.json` (`just/runner.just:124-158`). Both layers are ccache stores;
no build folder is kept.

### 1.8 What the prototype covers

The branch forked before gram, linalg, BLAS/OpenBLAS, the pixi-locked tools and
Clang on Linux. Bazel 9.3.3; rules_cc, rules_foreign_cc 0.17.0, rules_python
1.9.0, bazel_lib, Catch2 from the registry.

Covered:

- [x] Groups core, raw, crash as `sq_group` (library, an `alwayslink` `_module`
  copy, `cc_test`), with all warning and floating-point flags
  (`engine/bazel/flags.bzl`).
- [x] Flavours dev, release, coverage; tsan and lsan through `.bazelrc` configs.
- [x] `build_identity.hpp` rule (`identity.bzl`).
- [x] Must-not-compile, four cases with controls (`compile_test.bzl`).
- [x] asan and ubsan canaries; `replay_parse_version`.
- [x] cpptrace and RapidCheck from the submodules with our BUILD files.
- [x] DuckDB, duckdb-python, nanobind and the extension as one
  `rules_foreign_cc` CMake step; `_duckdb.abi3.so` linked by Bazel; `py_wheel`;
  one `py_test`.
- [x] Coverage as lcov.

Left out or stale:

- [ ] gram, linalg, `sq_blas`, OpenBLAS, Accelerate, `SQ_LINALG_VARIANTS`, the
  extension's gram and linalg sources.
- [ ] Crash's `test_report_directory`; raw's borrowed, demangle, blas, lapack
  and hardening-modes tests.
- [ ] Flavours debug, profile, fuzzing, mutate; tysan written but never run,
  with no hook library and no "group without tests".
- [ ] lsan, tsan, tysan canaries; llvm-dev's lsan canary.
- [ ] Fuzz targets (source not even compiled); moments and linalg replays.
- [ ] Bench programs, nanobench, `sq_hardening_modes`.
- [ ] Headers-alone; the libdwarf/zstd guard.
- [ ] SQL tests (`unittest`) and the sanitized DuckDB.
- [ ] `sq_groups.json` claims, layering, tidy, iwyu, clangd, Mull, CodeQL,
  leaks.
- [ ] Linux and Windows; the locked toolchain (it hard-codes
  `/opt/homebrew/opt/llvm`); `_GLIBCXX_ASSERTIONS`; static libstdc++;
  `-ffunction-sections`; the linker map; manylinux.
- [ ] The version: the module says `0+unknown`, the wheel `0+bazel`; `SQ_TARGET`
  missing from the identity; pins duplicated in `pins.bzl`.
- [ ] macOS floor 15.0 and tag `macosx_15_0`, where today's is 27.0.
- [ ] nanobind's `darwin-ld-cpython.sym` (it uses `-undefined dynamic_lookup`,
  `-shared` rather than `-bundle`).
- [ ] ccache or any per-file caching of DuckDB (one opaque, unsandboxed step;
  Python, numpy and nanobind come from `.venv`).
- [ ] The toolchain's extra default flags reaching DuckDB and ours
  (`docs/questions/archived/bazel-prototype.md:268-325`).
- [ ] pytest, stubs, docs, licences, the wheel checks, editable `uv sync`.

### 1.9 What will be awkward under Bazel

- **`compile_commands.json` has six readers**: `_licences.py`, `_groups.py`,
  `_tidy.py` (merges llvm-dev, release and the wheel into `engine/build/tidy`),
  `_ctest.py:404`, `.clangd`, and iwyu.
- **Ninja and CMake internals are read directly**: `build.ninja`'s `_duckdb`
  link statement (`_licences.py:445-487`); `ninja -t commands` and `-t deps`
  (`_groups.py:441, 461`); a dry run of a copied `build.ninja`
  (`_bench.py:428-451`); `ctest --show-only=json-v1` (`_ctest.py:218`,
  `_coverage.py:200`, `slow.just:17`); `CMakeCache.txt` (`_ctest.py:189`,
  `_memory.py:42`).
- **Fixed build-folder paths**: `build/<cache_tag>` and scikit-build-core's
  editable hook (`_groups.py:71-109`); `engine/build/<preset>` in
  `_bench.py:46-52`, `_layering.py:50`, `_mutate.py:185`, `_fuzz.py:39`,
  `_stores.py` (staleness markers `.sq-last-used`); workflow artifact globs
  `engine/build/*/*.exe`, `build/*/_duckdb.map` (`run.yml:118-124`,
  `wheels.yml:69`).
- **Generated files in the source tree**: `src/sqlearn/_native.pyi` (committed,
  made from the built module), `engine/.compiler-stamp`,
  `docs/_static/mathjax/`, `dist/.checked`, `validation/tests.json`,
  `engine/build/mull/`. The `unittest` runner also leaves empty folders
  `engine/extension/duckdb_unittest_tempdir/` and
  `engine/extension/engine/build/sqllogic/…`, present now and not ignored by
  git.
- **Absolute paths baked in**: `-fpass-plugin=<path>`; the linker map path;
  rpaths to `tools/.pixi/envs/default/lib`; `SQ_PYTHON` = `.venv/bin/python`;
  `--test-dir engine/extension`; `THIRD_PARTY.md` patterns such as
  `*/site-packages/nanobind` and `<build>/third_party/openblas`.
- **Configure-time probes** become toolchain facts: `-fstack-clash-protection`,
  `-Wlifetime-safety`, libc++ or libstdc++, MSVC ASan, `xcrun --show-sdk-path`.
- **Scoping tricks with no direct Bazel form**: `sq_flavor_levels_only` (strip
  `-O`/`-g` from defaults, keep `-DNDEBUG`); sanitizers everywhere in presets
  but not in the wheel; a hardening define removed from one target; a define on
  one source file; the same sources compiled with and without
  `SQ_CRASH_TEST_HOOKS` and `SQ_LINALG_VARIANTS`.
- **Tests that are builds**: must-not-compile runs `cmake --build` under a
  resource lock; canaries and the tysan gap run through `cmake -P` scripts.
- **Mull** reads `engine/mull.yml` by walking up from the build directory, needs
  `-grecord-command-line`, and survivor entries are `path:line:column`.
- **DuckDB is built three ways** with different options, and its extension build
  calls back into our CMake (`sqlearn_config.cmake`, `build_static_extension`,
  `sq_target_flavor`), so our flag functions must stay callable from CMake
  unless the extension is compiled by Bazel.
- **OpenBLAS is an ExternalProject** with a dummy `-DSQ_OPENBLAS_COMMIT`
  argument to force a rebuild.
- **uv coupling**: `uv sync` builds the module through the PEP 517 backend, and
  `uv.lock` holds sqlearn as a project whose version comes from git. The docs
  build, stubgen, pytest, the validation runners and the Python benchmarks all
  import the installed editable module.
- **GitHub caches are ccache stores** keyed by a shell hash of CMake inputs, and
  `scan.yml` needs CodeQL to see real compiles (no cache).
- **Checks of the tools**: `cmake/tools` and `validation/_tools.py` prove cmake,
  ctest and ninja come from `tools/bin` (`_ctest.py:64`); the pixi lock has no
  Windows platform and no Bazel or bazelisk.
- **Tests of the build itself**:
  `tests/engine/test_{build,pins,presets,sanitizers,coverage,groups_manifest,tidy,sqllogic}.py`
  assert on CMake files and build folders (by name and the prototype report; not
  opened).

## 2. Every piece and its fate

Costs are from [the question file](../../questions/archived/before-phase-4.md)
(`docs/questions/archived/before-phase-4.md`, tables of 2026-12-03) and
`docs/architecture/testing.md`, not measured again. Fates: **(a)** cached Bazel
test or action, by change; **(b)** full-tier target, on request; **(c)** plain
`just` command outside Bazel; **(d)** goes away. The fates are the research
agent's proposals. An empty cell is one the report gave no value for.

Five things the spec must settle first, because they cut across the tables:

- **Who builds the module that `.venv` imports.** Today `uv sync` builds it
  through scikit-build-core, which runs `engine/CMakeLists.txt`
  (`pyproject.toml` lines 14, 99, 105–162); uv's cache key is
  `engine/.compiler-stamp`. The hook, typing, docstrings, stubs, docs, the
  runners and the crash-report reader all read that module.
- **Checks that write into the source tree.** A Bazel test cannot do this. They
  are: the runners (`*.results.json`, `environment.json`), the coverage run
  (`validation/tests.json`), fuzz (merges into `engine/fuzz/corpus/`),
  `build stubs`, `build api`, `build site`.
- **Tests that read the repository by absolute path.** The question file counts
  46 of 68. Today's net is
  `tests/validation/test__checks.py::test_every_file_the_tooling_tests_read_is_a_tooling_input`.
- **Whether ccache stays under DuckDB's CMake step.** `_build_cache.py`,
  `just runner cache-hash`, `just runner stores` and half of `stores.md` depend
  on the answer.
- **Where the wheel's compile and link facts come from.** `_licences.py`,
  `_crash_report.py` and `test_presets.py` read
  `build/<tag>/compile_commands.json`, the link statement and the map.

### 2.1 check

| Piece | Tools | Inputs declared today | Grain | Systems | Cost | Fate |
|---|---|---|---|---|---|---|
| format | ruff format, rumdl fmt, clang-format, gersemi | `*.py *.pyi *.md *.cpp *.hpp`, CMake files; SETTINGS, `.clang-format`, `.gersemirc`, `engine/cmake` | per file | all | 7.6–9.7 s to skip | (a) per file; gersemi goes when the CMake files do |
| lint | ruff check, rumdl check | `*.py *.pyi *.md`; SETTINGS; the list of Python files | per file | all | | (a) per file; the Python file list is an input |
| spelling | typos | every file | per file | all | | (a) per file |
| typing | ty, mypy | `*.py *.pyi`, whole module fingerprint | whole | all | 12–13 s to skip | (a) whole program |
| docstrings | numpydoc, pydoclint | `src/*.py`, module fingerprint | per file | all | 12–13 s to skip | (a) per file |
| analysis | clang-tidy, then `_layering` | TIDY_INPUTS: engine sources, fuzz, `.clang-tidy`, CMake files, submodule commits | whole engine | macOS, Linux | 53 s | (a) per translation unit; layering by Bazel's deps |
| includes | include-what-you-use | same | whole engine | macOS | 21 s | (a) per translation unit |
| headers | clang on `sq_headers_alone` | same | whole | macOS, Linux | | (a) per header |
| links | pytest `test_links.py`, `test_commands.py` | `*.md`, the two tests, `tests/_justfile.py` | whole | all | | (a) one test |
| libraries | `_libraries` | `THIRD_PARTY.md`, `.gitmodules`, `tools/pixi.toml`, the page | whole | all | | (a) one test; `MODULE.bazel` joins the sources |
| lockfile | `uv lock --check` | none | each time | all | | (c) the hook's; needs uv and the build group |
| secrets | gitleaks on an export of the index | none | each time | all | | (c) the hook's; reads the index |
| devdata | grep of `src/sqlearn` | none | each time | all | ms | (c) in the hook; may also be (a) |
| stubs | nanobind stubgen, ruff, diff | none | each time | all | | (a) diff test against the built module |
| commits | commitlint over commits `origin/main` lacks | none | each time | all | 8.3–9.3 s | (c) reads git history |
| attribution | `_hygiene` | none | each time | all | | (c) reads git history |
| workflows | actionlint, zizmor | none | each time | all | | (a) one test over `.github/` |
| leftovers | `_hygiene` | none | each time | all | | (c) reads git's listing |
| files | `_hygiene` | none | each time | all | | (c) compares with `origin/main` |
| vulnerabilities | `uv audit` | none | each time | all; weekly on GitHub | | (c) needs the network |

`just check local all` cost 117 s after a C++ change and 59 s for a docs-only
commit.

### 2.2 test

| Piece | Tools | Inputs declared today | Grain | Systems | Cost | Fate |
|---|---|---|---|---|---|---|
| python | pytest via `_pytest_sets`, three passes | set `tooling`: TOOLING_INPUTS (all of `engine/` as text) and the module; sets `group:<n>` and `unclaimed` (empty today) | per set | all | 204–235 s | (a) one target per test file; `serial` becomes exclusive; 3.13 and 3.14 are (b) |
| engine | cmake, ninja, ctest via `_ctest`, preset `dev` | per label: program bytes, loaded libraries, data files, CTest entry, compiler | per group; `must_not_compile` one unit | all | 4–9 s | (a) one test per group program, each must-not-compile pair, the corpus replays |
| sql | DuckDB `unittest`, preset `sqllogic` | SQL_INPUTS and `core`'s fingerprint | whole | macOS, Linux | in the 156 s row | (a) per `.test` file if the runner is one shared target |
| sanitize | `_ctest` on `dev tsan lsan`, plus `tysan sqllogic-sanitize` on macOS | as engine, per preset | per group per preset | macOS, Linux | sqllogic-sanitize cold 11 min, 1.5 GB | `dev` stays (a); the rest (b), with the canaries |
| leaks | `leaks --atExit` on the release programs | CXX_BUILD, whole fingerprint | whole | macOS | in the 491 s row | (b) |
| fuzz | libFuzzer, `_fuzz` cap | CXX_BUILD, `engine/fuzz` less corpus, `core` | whole | macOS | 60 s a target, 3 targets | (b) as a run command: it writes the corpus |
| mutate | Mull 0.39.1, `_mutate` | CXX_BUILD, `core` and `raw` as text, `mull.yml` | whole | macOS | in the 491 s row | (b) per group |
| coverage | llvm-cov gate, then every Python test with pytest-cov | TOOLING_INPUTS, `tests`, `src`, whole fingerprint | whole | macOS | 210–227 s | (b) |
| `_audit-groups` | coverage wheel, `_audit` | | sweep only | macOS | up to an hour; never run in earnest | (d) |

The release proofs (fuzz, sanitize, leaks, mutate, package) took 491 s together.

### 2.3 validate, build, fmt, fetch, bench, clean, verify

| Piece | Tools | Inputs or memory today | Systems | Cost | Fate |
|---|---|---|---|---|---|
| validate gram | `python -m validation` | imported files, `uv.lock`, environment, `gram`'s fingerprint | all (skipped cases on Windows) | 20 s | (a) one target per runner; results written by a separate run step |
| validate linalg | same | same, `linalg` | all | 50 s | (a) same |
| build engine | cmake preset, ninja | Ninja's own | all | | (a); `preset=` becomes a config |
| build module | `uv sync --locked` | uv's cache keys | all | cold 3 min 36 s | open: see the first point above |
| build package | `uv build`, `_manylinux`, `_wheel`, `_licences` | `src`, CXX_BUILD, licence files, the checks | not proven on Windows | in the 491 s row | (b); the manylinux trial pulls an image |
| build docs | sphinx html and doctest, warnings as errors | `docs`, `src`, whole fingerprint | all | in the 156 s row | (a) one action |
| build site | docs, then a copy to `out=` | by hand | not Windows | | (c) writes a folder |
| build stubs | nanobind stubgen | by hand | all | | (c) writes a committed file |
| build api | `tests/public_api.py` | by hand | all | | (c) writes a committed file |
| fmt python, markdown, engine | ruff, rumdl, clang-format, gersemi | none | all | 1 s | (c) writes files |
| fetch mathjax | curl, sha512 | `.pinned` stamp | all | | (d) as a recipe: a pinned repository rule |
| fetch inventories | curl, intersphinx | files exist | all | | (c) network, unpinned |
| fetch mull | curl, sha256, `install_name_tool`, codesign | version and LLVM root | macOS | | (d) as a recipe: a pinned repository rule with the patch step |
| bench (6: `bench_buffer`, `bench_hardening`, `bench_linalg`, `duckdb_builds`, `gram`, `linalg`; `profile=yes` variant) | `_queue`, `_bench`, `_profile`, samply | identity record, load | this Mac | linalg pair 20–25 min | (c); Bazel builds the program, never as a test target |
| clean stale, builds | `_stores`, `rm -rf` | | local | | (c), rewritten for Bazel's folders |
| clean caches | `_github_caches`, gh | | GitHub | | (c) |
| verify | `_command`: lockfile, then check, test, validate, build; `_tree` | the passed tree | all | 17.4–18.8 min; deep 17 min to over an hour | by change becomes one Bazel test invocation; full is (b); tree memory, `dry=` reasons and `sweep` are (d) |

### 2.4 Plain commands and steps

| Piece | What it runs | Fate |
|---|---|---|
| setup | hooks path, `tools/fetch.sh`, `_tools`, stamp, doctor, submodules, `uv sync` | (c); Bazel joins the lock |
| doctor | `_tools` proof, each tool's version | (c); the tool list changes |
| stores | `_stores` | (c); rows rewritten |
| upgrade | `uv lock --upgrade`, inventories, verify | (c) |
| compilers | probe of C++26 macros | (c) |
| crash-report | `_crash_report` | (c); the map's path changes |
| pre-commit | `_prove`, ruff, ty, rumdl, typos, pydoclint, devdata, lockfile, gitleaks | (c) the hook's |
| runner tools, check, msvc, env, run, matrix, row | shell, `_runner`, `_places` | (c) |
| runner cache-hash, runner stores | ccache's two layers | (d) if Bazel's cache replaces ccache |
| release check-tag, check-ref, check-assets, assets | shell, `_wheel --assets` | (c) |
| `_compiler-stamp` | writes uv's cache key | (d) if uv no longer builds the module |
| `_prove` | `_tools` | (c) before each command |
| `_tools-build` | `uv sync --only-group build` | (c) while `uv lock` needs the backend |

## 3. Every module of `validation/`

14,799 lines.

| Module | Lines | What it does | Fate |
|---|---|---|---|
| `__init__` | 16 | package docstring | kept |
| `__main__` | 221 | runs the runners that changed, writes results, gates | changed: selection out; runs and gates only |
| `_audit` | 422 | audits group claims by coverage | deleted |
| `_bench` | 676 | which benchmarks are due; one recorded run | changed: identity from Bazel's output, not `_groups` or a Ninja dry run; records move out of `_checks` |
| `_build_cache` | 161 | ccache's two stores on a runner | changed or deleted, by the ccache decision |
| `_cases` | 575 | datasets, error measures, JSON of every runner | kept |
| `_checks` | 1,298 | TASKS, digests, records | deleted |
| `_command` | 572 | reads words, runs pieces, closing table, verify | changed: memory, dry reasons, sweep and tree go; two tiers |
| `_coverage` | 293 | C++ coverage gate | changed: profiles from Bazel; floor and the unmeasured-source rule stay |
| `_crash_report` | 646 | names a crash report's frames | changed, small: where the map is |
| `_ctest` | 711 | builds a preset, runs labels by identity | deleted |
| `_fuzz` | 68 | the corpus cap | kept |
| `_github_caches` | 299 | which Actions caches to delete | changed: the keys' rule |
| `_groups` | 904 | per-group fingerprints, manifest reader | deleted; `installed_build`, `WHEEL_BUILD`, `other_platform` need a home |
| `_hygiene` | 315 | commits, attribution, leftovers, files, workflows | changed, tiny: takes `_checks._listed` and `_root` in |
| `_layering` | 270 | DEPENDS against includes | changed (reads Bazel's graph) or deleted if strict deps cover it; rule 3, the stale dependency, has no Bazel twin |
| `_libraries` | 166 | every library has a verdict | changed, small: a fifth source |
| `_licences` | 773 | `THIRD_PARTY.md` against the wheel's build and link | changed: its facts come from Bazel |
| `_llvm` | 31 | the one LLVM prefix | kept |
| `_load` | 105 | idle machine, waiting | kept |
| `_manylinux` | 600 | tag and try the Linux wheel | kept |
| `_memory` | 117 | whether fast would run a type | deleted |
| `_mutate` | 290 | Mull's verdict against `mull.yml` | changed: where the programs are |
| `_places` | 205 | GitHub's places and stages | changed: the stages' words |
| `_profile` | 651 | samply summary and comparison | changed: the profile binary's path and identity |
| `_pytest_sets` | 538 | Python tests by set, three passes, suite | deleted |
| `_queue` | 207 | due benchmarks in turn, idle | changed: presets become targets |
| `_record` | 310 | a runner's record | deleted |
| `_remote` | 367 | starts runs on GitHub, prints their table | kept |
| `_runner` | 238 | what a runner runs | kept |
| `_stores` | 654 | the Mac's stores, stale, trim | changed: rows |
| `_sweep` | 99 | when a whole sweep last passed | deleted |
| `_tests_report` | 112 | pytest plugin writing `tests.json` | changed or deleted: it writes into the tree |
| `_tidy` | 364 | one compile database from three builds | deleted; its "no source skipped unseen" rule needs a home |
| `_tools` | 968 | proof that the tools are the locked ones | changed, small: Bazel in the lock; its identity feeds Bazel, not records |
| `_tree` | 136 | the tree that passed | deleted |
| `_version` | 20 | release part of the version | kept |
| `_wheel` | 248 | checks a release wheel | kept |
| `_words` | 153 | reads a command's words | changed, small: the depths |

Totals: **deleted 4,899** (10 modules), **kept as is 2,268** (10), **kept but
changed 7,632** (19). The question file's "4,805 lines" counts `_layering` and
not `_tidy`.

Also under `validation/`: `sqlearn/gram/validate_gram.py` (728),
`sqlearn/linalg/validate_linalg.py` (1,048) and
`benchmarks/{duckdb_builds,gram,linalg}.py` (323, 859, 708) are kept. The
benchmarks' `GROUPS` constant is checked against `sq_add_group` in CMake and
needs a new reference.

## 4. Every test file under `tests/`

79 files, 1,320 tests, 25,080 lines.

Fates: **D** deleted, **K** kept, **E** kept and edited with its changed module,
**R** rewritten for Bazel.

| Path | Tests | Lines | Tests what | Fate |
|---|---|---|---|---|
| `_justfile.py` | 0 | 132 | reads the justfile for tests | K |
| `assumed/sitecustomize.py` | 0 | 53 | fakes the tools' proof in child processes | K |
| `conftest.py` | 0 | 254 | scratch CMake engine for `_ctest` | D |
| `public_api.py` | 0 | 58 | writes the API list | K |
| `test_environment.py` | 4 | 79 | DuckDB answers, numpy alone, spilling | K |
| `checks/test_actions.py` | 53 | 863 | workflow shape, cache layers | R |
| `checks/test_engine_groups.py` | 6 | 101 | a group reruns when its program changed | D |
| `checks/test_justfile.py` | 21 | 341 | the justfile's layout and metadata | E |
| `checks/test_pins_check.py` | 6 | 151 | `sq_check_pins()` by `cmake -P` | R |
| `checks/test_tasks.py` | 29 | 710 | the selection behind the recipes | D (4 move: stamp, doctor, setup's submodules, tests report) |
| `checks/test_tools_by_path.py` | 62 | 1,102 | every recipe takes the locked tools | E (about 20 are CMake's toolchain files: R) |
| `checks/test_tools_fetch.py` | 57 | 963 | `tools/fetch.sh` | K |
| `checks/test_workflows.py` | 33 | 755 | actions pinned, release checks, runner check, cache hash | E (12 cache-hash tests follow ccache) |
| `docs/test_commands.py` | 1 | 48 | every command named exists | K |
| `docs/test_conf.py` | 2 | 54 | Sphinx configuration | K |
| `docs/test_links.py` | 4 | 182 | every link and `related:` path | K |
| `docs/test_site.py` | 6 | 82 | the Pages site | K |
| `engine/test_bindings.py` | 6 | 91 | a connection crossing into C++ | K |
| `engine/test_bound_types.py` | 1 | 27 | no nanobind type bound | K |
| `engine/test_build.py` | 17 | 330 | the module is sqlearn's build; the stamp | R (5 stamp tests D) |
| `engine/test_coverage.py` | 7 | 116 | coverage and mutate presets | R |
| `engine/test_crash_report.py` | 3 | 92 | a crash leaves a report | K |
| `engine/test_extension.py` | 7 | 147 | extension present, nothing downloads | K |
| `engine/test_gram_memory.py` | 1 | 103 | `sqlearn_gram` holds only its states | K |
| `engine/test_groups_manifest.py` | 3 | 113 | `sq_groups.json` | D |
| `engine/test_linalg_memory.py` | 8 | 204 | linalg memory is DuckDB's | K |
| `engine/test_package.py` | 3 | 24 | public names | K |
| `engine/test_pins.py` | 5 | 130 | submodules at `pins.cmake` | R |
| `engine/test_presets.py` | 23 | 749 | presets and flags | R |
| `engine/test_raw_layer.py` | 1 | 33 | raw allocation only in the raw layer | K |
| `engine/test_sanitizers.py` | 28 | 680 | sanitizer presets, canaries, ccache, leaks recipe | R |
| `engine/test_sqllogic.py` | 6 | 155 | sqllogic preset, the `sql` label | R |
| `engine/test_steady_memory.py` | 1 | 94 | no growth over 100,000 calls | K |
| `engine/test_tidy.py` | 4 | 155 | must-not-pass-tidy, headers alone | R |
| `githooks/test_commit_msg.py` | 22 | 441 | commit-msg hook | K |
| `githooks/test_pre_commit.py` | 12 | 295 | pre-commit hook | K |
| `githooks/test_pre_commit_secrets.py` | 5 | 146 | gitleaks in the hook | K |
| `githooks/test_pre_merge_commit.py` | 3 | 130 | merge hook | K |
| `validation/conftest.py` | 0 | 177 | scratch groups, manifest, compile database | D |
| `validation/test___main__.py` | 22 | 359 | runners: run, record, gate | E (about 14 on records go) |
| `validation/test__audit.py` | 8 | 177 | the audit | D |
| `validation/test__bench.py` | 26 | 400 | due list, the one run, loaded | E |
| `validation/test__build_cache.py` | 17 | 302 | ccache's two stores | E, or D with ccache |
| `validation/test__cases.py` | 11 | 161 | error measures, datasets | K |
| `validation/test__checks.py` | 59 | 1,022 | records and digests | D |
| `validation/test__command.py` | 51 | 693 | pieces, table, verify, sweep | E (about 20 on dry, sweep and tree go) |
| `validation/test__coverage.py` | 6 | 129 | the C++ gate | E |
| `validation/test__crash_report.py` | 19 | 443 | reading a report | K |
| `validation/test__ctest.py` | 19 | 311 | a group's identity | D |
| `validation/test__fuzz.py` | 6 | 81 | the corpus cap | K |
| `validation/test__github_caches.py` | 29 | 423 | which caches go | E |
| `validation/test__groups.py` | 45 | 724 | fingerprints | D |
| `validation/test__hygiene.py` | 26 | 340 | commits and files checks | K |
| `validation/test__layering.py` | 15 | 260 | layering | E, or D with its module |
| `validation/test__libraries.py` | 7 | 163 | libraries' review | K |
| `validation/test__licences.py` | 40 | 692 | the licence check | E |
| `validation/test__llvm.py` | 3 | 51 | the LLVM prefix | K |
| `validation/test__load.py` | 6 | 58 | idle | K |
| `validation/test__manylinux.py` | 56 | 982 | the Linux wheel's trial | K |
| `validation/test__memory.py` | 11 | 147 | what a type remembers | D |
| `validation/test__mutate.py` | 7 | 148 | Mull's verdict | K |
| `validation/test__places.py` | 15 | 170 | the places' table | E |
| `validation/test__profile.py` | 28 | 628 | profile summary | K |
| `validation/test__pytest_sets.py` | 34 | 507 | the sets | D |
| `validation/test__queue.py` | 13 | 267 | the queue | E |
| `validation/test__record.py` | 20 | 256 | runner records | D |
| `validation/test__remote.py` | 32 | 454 | starting GitHub runs | K |
| `validation/test__runner.py` | 15 | 319 | what a runner runs | K |
| `validation/test__stores.py` | 31 | 583 | stores | E |
| `validation/test__sweep.py` | 5 | 85 | the last sweep | D |
| `validation/test__tests_report.py` | 7 | 153 | the `tests.json` plugin | E, or D |
| `validation/test__tidy.py` | 7 | 119 | the tidy compile database | D |
| `validation/test__tools.py` | 64 | 1,491 | the tools' proof | K |
| `validation/test__tree.py` | 11 | 123 | the passed tree | D |
| `validation/test__wheel.py` | 18 | 367 | the wheel's checks | E |
| `validation/test__words.py` | 11 | 151 | reading words | E |
| `validation/test_duckdb_builds.py` | 12 | 133 | that benchmark's queries | K |
| `validation/test_gram_benchmark.py` | 34 | 479 | gram benchmark's SQL and caps | K |
| `validation/test_linalg_benchmark.py` | 24 | 369 | linalg benchmark's checks | K |

| Fate | Files | Tests | Lines |
|---|---|---|---|
| Deleted | 15 | 257 | 4,826 |
| Rewritten for Bazel | 9 | 149 | 3,329 |
| Kept, edited with its module | 17 | 417 | 7,147 |
| Kept | 38 | 497 | 9,778 |

## 5. Properties that must still hold

Properties pinned today that need a home, each with what pins it today.

| Property | Pinned by |
|---|---|
| No build sets fast math | `tests/engine/test_presets.py::test_no_preset_sets_fast_math` |
| No FMA contraction (`-ffp-contract=off`) | `…test_presets.py::test_our_sources_never_contract_to_fma` |
| The wheel's strict warning flags | `…::test_the_wheel_compiles_our_sources_with_the_strict_flags` |
| Release hardening on the wheel and optimised builds only | `…::test_the_wheel_compiles_our_sources_with_the_release_hardening`, `…::test_the_optimised_flavours_alone_carry_the_release_hardening`, `…::test_every_flavour_hardens_whichever_standard_library_it_gets`, `…::test_the_stack_clash_probe_asks_each_compiler_its_own_way` |
| One optimisation level; `assert` off only where the build type says | `…::test_our_compile_lines_carry_one_optimisation_level`, `…::test_assert_is_off_exactly_where_the_build_type_turns_it_off` |
| The wheel holds nothing of the test builds | `…::test_the_wheel_build_has_nothing_of_the_test_builds` |
| Every build compiles with the locked Clang where it should | `…::test_every_preset_compiles_with_the_locked_clang`; `tests/checks/test_tools_by_path.py::test_nothing_asks_for_gcc`, `::test_no_other_builder_is_set_up`, `::test_no_build_folder_here_names_homebrews_tools` |
| No module scanning; link options only on linking targets; function sections on Linux | `…test_presets.py::test_no_source_is_scanned_for_modules`, `::test_link_options_go_only_on_targets_that_link`, `::test_our_linux_code_gives_each_function_its_own_section` |
| Every test has a label and a 300 s timeout | `tests/validation/test__ctest.py::test_a_test_without_a_label_is_refused_with_a_fix`, `::test_a_test_without_a_timeout_is_refused_with_a_fix` |
| A build with no test fails, never skips | `tests/checks/test_engine_groups.py::test_a_build_with_no_test_is_a_failure_not_a_skip`; `tests/validation/test__pytest_sets.py::test_a_set_whose_passes_all_collect_nothing_fails` |
| Each sanitizer is on: its canary must be failed with the report | `tests/engine/test_sanitizers.py::test_a_canary_passes_only_when_its_sanitizer_failed_it`, `::test_each_sanitizer_preset_has_its_canaries_alone`, `::test_each_sanitizer_has_a_preset_of_its_flavour`, `::test_the_sanitize_type_runs_every_sanitizer_preset`, `::test_the_sanitize_type_runs_the_sql_tests_under_the_sanitizers` |
| The flavour's sanitizer options come before the user's, who wins | `…::test_a_flavours_options_go_before_the_users`, `::test_a_users_option_wins_over_the_flavours` |
| TypeSanitizer's hook is still needed, and loaded | `…::test_the_gap_check_passes_while_typesanitizer_fails_the_unhooked_program`, `::test_a_closed_gap_says_to_delete_the_hook`, `::test_every_program_of_tysan_loads_the_hook_but_the_unhooked_one` |
| Only `crash` is left out of tysan and of leaks | `…::test_only_the_crash_group_is_left_out_of_tysan`, `::test_only_the_crash_group_is_left_out_of_leaks_engine`, `::test_leaks_engine_fails_when_it_finds_no_program` |
| A test's data is files, never a directory | `…::test_a_tests_data_directory_is_refused_with_a_fix` |
| Must-not-compile cases fail for the right reason | no Python test: the control twin in `engine/tests/CMakeLists.txt` lines 33–61 (same source, warning off, must compile); rerun on a header change by `tests/validation/test__ctest.py::test_a_must_not_compile_test_reruns_when_a_header_changes` |
| clang-tidy refuses raw `new` and pointer arithmetic outside raw | `tests/engine/test_tidy.py::test_a_raw_new_fails_tidy`, `::test_pointer_arithmetic_outside_raw_fails_tidy`, `::test_the_raw_layer_relaxes_only_its_pointer_checks` |
| Every header compiles alone, the bindings' too | `…test_tidy.py::test_every_header_compiles_alone`; `…test_presets.py::test_headers_alone_builds_the_bindings_headers` |
| Raw allocation only in the raw layer | `tests/engine/test_raw_layer.py::test_the_raw_allocation_is_named_only_in_the_raw_layer` |
| Analysis reads our sources alone, and none is skipped | `tests/validation/test__tidy.py::test_the_sources_are_ours_alone`, `::test_each_source_comes_from_the_build_that_compiles_it`; `tests/validation/test__checks.py::test_the_cxx_checks_read_our_cxx_and_not_the_submodules` |
| Layering holds on the real engine | `tests/validation/test__layering.py::test_the_real_engine_has_no_problems`; `tests/engine/test_groups_manifest.py::test_every_source_directory_is_a_group_or_shared` |
| The wheel links nothing from outside its build | `tests/validation/test__licences.py::test_a_foreign_archive_linked_into_duckdb_fails`, `::test_only_the_systems_libraries_are_linked_by_name`, `::test_on_linux_only_libc_and_the_compiler_runtime_pass`; `tests/engine/test_build.py::test_the_module_needs_no_libstdcxx`, `::test_the_module_keeps_its_library_to_itself` |
| Licence rows: every compiled file listed, allowed, digest-pinned | `…test__licences.py::test_the_real_file_passes_against_the_wheels_build`, `::test_a_gpl_row_fails`, `::test_a_licence_text_changed_since_its_row_fails`, `::test_a_static_library_the_linker_took_by_itself_needs_a_row`, `::test_on_linux_a_build_without_its_map_fails` |
| The wheel: one module, abi3, checked installed, built in isolation, macOS 27 | `tests/validation/test__wheel.py::test_check_wheel_refuses_two_modules`, `::test_the_package_type_checks_the_wheel_it_builds`; `tests/engine/test_build.py::test_the_wheel_is_built_in_isolation`, `::test_the_module_and_the_wheel_target_macos_27` |
| The Linux wheel is tried offline, glibc 2.28 | `tests/validation/test__manylinux.py::test_nothing_in_the_image_reaches_the_network`, `::test_a_wheel_above_glibc_2_28_is_refused` |
| The submodules sit at their pins, unedited | `tests/engine/test_pins.py::test_each_pin_is_the_submodules_commit`, `::test_a_submodule_with_local_edits_fails_the_configure`; `tests/checks/test_pins_check.py` (all 6) |
| The module is sqlearn's DuckDB, extensions in, nothing downloads | `tests/engine/test_build.py::test_duckdb_is_sqlearns_build`, `::test_the_official_extensions_are_compiled_in`; `tests/engine/test_extension.py::test_nothing_downloads_by_itself` |
| The SQL test target runs every file under the SQL tests, and only ours | `tests/engine/test_sqllogic.py::test_the_sql_label_runs_only_the_extensions_tests`, `::test_the_test_set_takes_every_file_the_runner_runs` |
| Coverage: locked LLVM, floor, bindings out, no unmeasured source | `tests/engine/test_coverage.py::test_the_coverage_flavour_instruments_with_source_based_coverage`; `tests/validation/test__coverage.py::test_the_gate_fails_below_the_floor_of_lines`, `::test_a_source_no_program_compiles_is_unmeasured` |
| Mull leaves out only the bindings, builds without a cache, 10 s floor | `tests/validation/test__mutate.py::test_mull_leaves_out_only_the_bindings`, `::test_a_mutant_run_gets_ten_seconds_before_it_times_out`; `tests/engine/test_coverage.py::test_the_mutate_flavour_builds_without_ccache` |
| The fuzz corpus keeps its cap | `tests/validation/test__fuzz.py::test_the_committed_corpus_keeps_the_cap`, `::test_the_fuzz_recipe_passes_max_len_and_checks_the_cap` |
| No check runs a benchmark | `tests/validation/test__command.py::test_verify_runs_every_piece_of_every_task`; `tests/validation/test__remote.py::test_a_benchmark_never_starts_elsewhere`; `tests/validation/test__bench.py::test_due_runs_nothing`; `tests/checks/test_actions.py::test_nothing_else_starts_by_itself` |
| A proof changes no committed file | `tests/checks/test_justfile.py::test_verify_leaves_out_only_what_changes_a_committed_file_or_repeats` |
| The hook installs and downloads nothing, and takes only the locked tools | `tests/githooks/test_pre_commit.py::test_the_environment_is_not_synced_from_the_copy`; `tests/checks/test_tools_by_path.py::test_a_hook_takes_no_other_commitlint`, `::test_a_hook_without_the_tools_takes_no_other`, `::test_the_hooks_checks_prove_the_tools_too` |
| The tools are proved once a command, and a pass with other tools is not recorded | `…test_tools_by_path.py::test_the_tools_are_proved_once_a_command`; `tests/validation/test__checks.py::test_a_pass_with_other_tools_is_not_recorded`; `tests/validation/test__ctest.py::test_a_moved_tool_reruns_every_group` |
| A rebuilt Clang package recompiles everything | `tests/engine/test_sanitizers.py::test_a_rebuilt_clang_compiles_everything_again`, `::test_ccache_gives_a_rebuilt_clang_no_old_object` |
| A relink of the same objects is the same bytes | `tests/validation/test__ctest.py::test_a_relinked_program_of_the_same_objects_is_not_rerun` |
| A failing piece hides no other | `tests/validation/test__command.py::test_a_failing_piece_hides_no_other_and_gives_the_exit_code` |
| Workflows: actions pinned to commits, one-line steps, release checks | `tests/checks/test_workflows.py::test_every_action_is_pinned_to_a_commit`, `::test_every_run_step_is_one_line`, `::test_a_release_run_on_another_commit_is_refused` |
| Stubs and the public API match | `tests/engine/test_bindings.py::test_the_stubs_match_the_engines_module`; `tests/engine/test_package.py::test_the_public_api_is_the_recorded_one` |

## 6. Outside any build graph

- **Git hooks** (`.githooks/pre-commit`, `pre-merge-commit`, `commit-msg`).
  pre-commit exports the index to a temporary folder and runs `just pre-commit`
  there against the checkout's `.venv` with `UV_NO_SYNC=1` and `SQ_TOOLS`. It
  has no `.git`, remembers nothing, and refuses a checkout without `.venv`. If
  the hook calls Bazel, it runs on an exported tree in a new path each time,
  which is a cold workspace.
- **The benchmark queue.** `_queue`, `_bench`, `_profile` and `_load` wait for
  an idle machine (load under a quarter of the cores), record `bench-<name>` and
  `profile-<name>` in `sqlearn-checks/` with the load, and keep a loaded run
  due. The records must outlive `_checks.record_dir`, and the identity needs a
  Bazel source.
- **Stores** (`stores.md`, `_stores`, `clean`):
  - Go or shrink: `engine/build/<preset>/`, `engine/build/tidy/`,
    `engine/build/mull/`, `build/<tag>/` and the audit's, `.venvs/coverage`,
    `sqlearn-checks/`, `sqlearn-passed`, `sqlearn-validation`, the
    `.sq-last-used` markers, uv's built copies of sqlearn (if uv stops building
    it), and on GitHub the two ccache layers.
  - New, each needing an owner, a bound and a cleaner: Bazel's output base and
    its symlinks in the checkout, its disk cache (unbounded by default), its
    repository and download cache, bazelisk's downloads, any remote or Actions
    cache for Bazel, and DuckDB's CMake build tree inside Bazel.
  - `tests/validation/test__stores.py::test_every_store_of_the_page_is_listed`
    holds the page to the code.
- **The tools' proof.** `_tools` runs before every command (0.37 s), in `setup`,
  `doctor` and the hook. Its identity leads every digest today; under Bazel it
  must be an input of the toolchain, or a moved tool reruns nothing. Xcode's
  build (`tools/expected.toml`) is in no lock.
- **GitHub place commands.** `just test linux x64 python` goes through
  `_remote`, `run.yml`, `_runner` and `_places`' stage table; a runner writes
  rows to an artifact. The stages' words and the `prepare`, `cache-restore` and
  `cache-save` actions change. A known fault is left: a 404 just after a run
  starts.
- **The crash report reader** reads `build/<cache tag>/_duckdb.map`, or a
  release's `--map` asset written by `just release assets`.
- **`just setup` and `just doctor`.** setup sets the hooks path, fetches and
  proves the tools, writes the compiler stamp, fetches submodules and runs
  `uv sync`. doctor names cmake, ninja and ccache by hand.
- **Also outside:** `upgrade`, `compilers`, `release *`, `fetch inventories`,
  `check vulnerabilities`, commits, attribution, and `clean caches`.

## 7. Docs that name commands

Docs that name commands, CMake, presets, ccache or the selection. The numbers
are lines of each file as read on 2026-12-03.

- **`CLAUDE.md`**: 98 (CMake under `just`); 124 (`just verify local deep`); 140
  (`just bench local all`); 219–225 (`just setup`, `just doctor`); 227–233 (the
  grammar, fast, deep, sweep); 234–240 (before every commit, `just pre-commit`,
  `just fmt local all`, "the CMake files"); 241–252 (`just verify local`,
  `dry=yes`, deep); 253–254 (`just --list`); 289 (`just check local links`).
- **`HANDOFF.md`** (working tree): 7, 12 (verify); 69–70 (CMake, Ninja, ccache
  in the lock); 84–85, 243 (`just test linux`); 90–91, 110, 166 (bench); 155
  (`test_presets.py:134`); 172–173 (the per-task rule); 198–202 (#91, sweep,
  fingerprint, sandbox); 213 (ccache); 224 (`just verify macos`); 235–237 (ninja
  dry run); 249 (`just build local all`); 259–266 (ccache, CMake remembers
  tools); 316–321, 336.
- **`README.md`**: 17–18 (`brew install uv just libomp`, `just setup`).
- **`docs/adr/index.md`**: 24 (0008, just); 25 (0080, the engine stays on CMake:
  to be superseded and moved under "Archived").
- **`docs/architecture/testing.md`**: nearly the whole page.
  - 35–51 (tier tables), 53–70 (tree memory), 74–84 (passes), 98–108
    (`tests.json`), 110–233 (how each check finds what changed), 235–289 (C++
    groups, CTest), 291–309 (sqllogic preset), 323–355 (fuzzing preset).
  - 357–406 (sanitizer presets), 430–437 (leaks), 447–460 (coverage preset),
    478–504 (mutate preset), 512–529 (licence and libraries commands), 531–663
    (selecting by group, all), 665–733 (benchmarks' identity and presets),
    740–775 (runner records), 785–796.
- **`docs/architecture/setup.md`**: 16–29, 39–44, 76–82, 90–97, 103–117 (ccache,
  `uv run` builds the module, `_tools-build`), 123 (`pins.cmake`), 132, 154–163
  (presets, flavours, CTest), 166–174, 184–203 (logs, the hook's cures), 231–245
  (clangd and `compile_commands.json`, `engine/build/tidy/`), 268–290.
- **`docs/architecture/stores.md`**: 15–26, 33–35, 53–117 (OpenBLAS's build, the
  two ccache layers, cache-hash, MSVC and ccache), 178–188 (the Mac's rows),
  190–204.
- **`docs/architecture/validation.md`**: 107–108, 116–131, 142–163.
- **`docs/architecture/workflow.md`**: 32–43, 68.
- **`docs/architecture/layout.md`**: 19, 34–35, 47, 52.
- **`docs/architecture/overview.md`**: 117, 133, 286–288.
- **`docs/architecture/python-versions.md`**: 5, 25, 34.
- **`docs/architecture/writing.md`**: 50–59, 75.
- **`docs/architecture/crash-reports.md`**: 62, 85.
- **`docs/architecture/libraries.md`**: 13, 49–63 (OpenBLAS built by CMake),
  111, 119, and the rows at 136–183 for ccache, cmake, ninja, gersemi,
  scikit-build-core and each tool's `just` command. Bazel needs a row, or
  `check libraries` fails.
- **`docs/agents/traps.md`**: 46–128 (caches, ccache, keys, `CMakeCache.txt`),
  143–163, 231–256, 266–286, 301–313, 333–336, 390, 402. Many already name
  recipes that are gone (`just done`, `just links`, `just tidy-engine`); the
  page is history.
- **No hits**:
  `docs/agents/{domain,issue-tracker,triage-labels,working-with-tomas}.md`,
  `docs/architecture/{README,index,engine-inventory}.md`.
- **Not asked but bound to these**: `docs/specs/justfile.md`,
  `docs/specs/selection-by-group.md` (still "draft"), the comments at the top of
  the `justfile` and each `just/*.just`, and `tests/docs/test_commands.py`,
  which fails on any doc naming a command that no longer exists.

## 8. Bazel as read on 2026-12-03

No pain-point write-up for exactly this shape (large foreign CMake dependency,
one extension module, uv) turned up; §8.11 is assembled from issue trackers and
rule source. Unversioned bazel.build pages document HEAD (the Bazel 10 line);
where 9.3.3 differs I say so. "Not confirmed" marks what no source settled.

### 8.1 Bazel itself

- **Releases:** latest and active LTS is 9.3.3 (2026-11-19), supported to
  Dec 2028. Bazel 8 is in maintenance (8.9.0, to Dec 2027); Bazel 7 (7.7.3) ends
  Dec 2026. 10.0.0rc4 is a pre-release of the same date. A new LTS comes about
  every 12 months, minors about every 2 months. https://bazel.build/release,
  https://github.com/bazelbuild/bazel/releases
- **conda-forge:** `bazel` 9.3.3 exists for osx-arm64, linux-64, linux-aarch64
  and win-64; `bazelisk` 1.31.0 for the same plus win-arm64.
  https://api.anaconda.org/package/conda-forge/bazel,
  https://api.anaconda.org/package/conda-forge/bazelisk
  Tried on 2026-12-03: its package is a wrapper that needs a JDK package and
  reports 9.3.2, so the binary is Bazel's own release (spec §6.1).
- **Spec:** the pixi lock can pin `bazel` 9.3.3 directly, with no bazelisk; plan
  for 10.0 landing soon.

### 8.2 C++ toolchains

- **Versions (BCR):** rules_cc 0.2.29 (2026-11-30), apple_support 2.13.0
  (2026-12-01, "compatible with 7.4.x+ LTS, 8.x LTS, 9.x LTS"), toolchains_llvm
  1.13.0. https://github.com/bazelbuild/bazel-central-registry/tree/main/modules
- **(a) Apple clang:** having `bazel_dep(apple_support)` is the whole setup, and
  it "must come above rules_cc" in `MODULE.bazel`. Set `DEVELOPER_DIR` so the
  toolchain is invalidated when Xcode changes. The README lists Xcode 16.x, 26.x
  and 27.x. https://github.com/bazelbuild/apple_support/blob/master/README.md
- **(b) Local LLVM at a fixed path, three routes:**
  - toolchains_llvm:
    `llvm.toolchain_root(name=..., targets=[...], path="/abs/path")`, documented
    as "Absolute path to a system LLVM distribution". macOS keeps the SDK's
    libc++.
    https://github.com/bazel-contrib/toolchains_llvm/blob/master/toolchain/extensions/llvm.bzl
  - rules_cc rule-based toolchain (`cc_toolchain`, `cc_tool_map`, `cc_tool`,
    `cc_args`, `cc_feature`): flags are only what you list in `args`, plus
    legacy features.
    https://github.com/bazelbuild/rules_cc/blob/main/docs/toolchain_api.md
  - Hand-written `cc_toolchain_config`: add the `no_legacy_features` feature to
    stop Bazel adding its own.
    https://bazel.build/docs/cc-toolchain-config-reference
- **Default flags, apple_support:** feature `default_compile_flags` adds
  `-D_FORTIFY_SOURCE=1`, `-fstack-protector`, `-Wall`, `-Wthread-safety`,
  `-fno-omit-frame-pointer`, and `-g0 -O2 -DNDEBUG` in opt. Of the two `-std`
  flags I found, only `-std=gnu++17` for Objective-C++ is in that feature.
  https://github.com/bazelbuild/apple_support/blob/master/crosstool/cc_toolchain_config.bzl
- **Default flags, rules_cc auto-configured:** `-std=c++17` (override with
  `BAZEL_CXXOPTS`), `-fstack-protector`, `-Wall`, `-O2 -D_FORTIFY_SOURCE=1`.
  https://github.com/bazelbuild/rules_cc/blob/main/cc/private/toolchain/unix_cc_configure.bzl
- **Default flags, toolchains_llvm:** `compile_flags`, `cxx_flags`,
  `opt_compile_flags`, `dbg_compile_flags` and `link_flags` each "replac[e] the
  default values"; `cxx_standard` defaults to c++17.
  https://github.com/bazel-contrib/toolchains_llvm/blob/master/toolchain/internal/repo.bzl
- **Switching defaults off:** `--features=-default_compile_flags` ("Specifying
  -{feature} will disable the feature"). I did not test that this leaves a
  working apple_support toolchain: not confirmed.
  https://bazel.build/versions/9.3.3/reference/command-line-reference
- **`layering_check`:** a feature, enabled per target, per package or with
  `--features=layering_check`. apple_support defines it only when a module map
  exists; toolchains_llvm documents it as "Linux only".
- **`parse_headers`:** a feature in both toolchains (rules_cc needs a
  `parse_headers` tool path). `--process_headers_in_dependencies` extends it to
  dependencies.
- **Spec:** only a rule-based or hand-written toolchain gives "our flags only".
  With apple_support, disabling `default_compile_flags` must be proved by
  reading the command lines (`aquery`).

### 8.3 rules_foreign_cc (0.17.0, 2026-10-25)

- **Huge tree:** the action deletes its build directory before and after every
  run (`##rm_rf## $$BUILD_TMPDIR$$`), so any input change rebuilds the whole
  CMake project; Bazel caches only the final outputs.
  https://github.com/bazel-contrib/rules_foreign_cc/blob/main/foreign_cc/private/framework.bzl
- **Sandbox:** target `tags` become execution requirements, so
  `tags = ["no-sandbox"]` works. `block-network` is added unless
  `requires-network` is set.
- **Ninja:** default generator is Unix Makefiles on macOS and Linux, Ninja on
  Windows; `generate_args = ["-GNinja"]` selects it and a Ninja toolchain is
  registered.
  https://github.com/bazel-contrib/rules_foreign_cc/blob/main/foreign_cc/cmake.bzl
- **Parallelism:** issue #329 has been open since 2019; maintainers prefer Ninja
  or `make -j` over `CMAKE_BUILD_PARALLEL_LEVEL` because the latter enters the
  cache key. HEAD has resource-set sizes (tiny to enormous, 1 to 16 CPUs) and a
  `parallelism_overcommit` setting; whether 0.17.0 includes them is not
  confirmed. https://github.com/bazel-contrib/rules_foreign_cc/issues/329
- **ccache:** no supported recipe. Issue #981 (closed) shows a host ccache
  failing with "Read-only file system" in the sandbox and points to
  bazelbuild/bazel#12124. `CMAKE_C_COMPILER_LAUNCHER` through `cache_entries`
  with a writable path or `no-sandbox`: not confirmed.
- **Keeping Bazel's flags out:**
  - Toolchain flags and global `--copt`/`--cxxopt` are passed into CMake
    (`ctx.fragments.cpp.copts` in `cc_toolchain_util.bzl`), and "Toolchain
    values come first".
  - The target's `features = ["-..."]` is honoured (`ctx.disabled_features`).
  - A source comment says an empty-string cache entry suppresses a toolchain
    value; whether that covers the generated toolchain file is not confirmed.
  - `generate_crosstool_file = False` passes values as `-D` instead.
  - The issue asking for a filter (#965) is still open.
    https://github.com/bazel-contrib/rules_foreign_cc/issues/965
- **Several outputs from one step:** `out_static_libs`, `out_include_dir`,
  `out_binaries`, `out_data_dirs` and `out_data_files` on one `cmake()`. Each
  file is its own output group (plus `gen_dir`); the `runnable_binary` macro in
  `foreign_cc/utils.bzl` wraps a built executable.
- **Windows/MSVC:** the docs say start Bazel in an MSYS2 shell (the action is
  `run_shell`, bash required); tested generators are "Visual Studio 15, Ninja
  and NMake". `allow_building_in_tmp` gives short paths. Open Windows issues:
  #1280, #1047.
- **Spec:** treat DuckDB as one coarse, non-incremental action; our global copts
  leak into it unless stripped; ccache inside it is a risk item.

### 8.4 Python (rules_python 2.5.2, 2026-12-01)

- **pytest:** `pytest_test` (`@rules_python//python:pytest_test.bzl`, added
  2.5.0) writes its own `main`, takes `python_versions = [...]` and makes one
  test per version. It needs `pytest` and `pytest-bazel` in the `@pypi` hub.
  Per-file granularity means one `pytest_test` per file. HEAD docs say
  `pytest-bazel>=1.0`; the 2.5.0 changelog says it uses `pytest-randomly` and
  `pytest-shard`.
  https://github.com/bazel-contrib/rules_python/blob/main/docs/pytest.md
- **uv:** `pip.parse(uv_lock = "//:uv.lock")` reads the lock directly (basic
  support 2.2.0; works without `requirements_lock` since 2.3.0). Open regression
  since 2.5.0: #4556, `all_whl_requirements` fails for platform-exclusive
  packages. rules_uv is 0.89.2 and not needed for this.
  https://rules-python.readthedocs.io/en/latest/pypi/lock.html
- **Wheel:** `py_wheel` `platform` defaults to `any` and `abi` to `none`; both
  must be set by hand or by `select()`. Make variables `$(PY_WHEEL_ABI_TAG)` and
  `$(PY_WHEEL_PYTHON_TAG)` exist since 2.5.0. auditwheel or delocate
  integration: not confirmed.
  https://github.com/bazel-contrib/rules_python/blob/main/docs/howto/build-a-wheel.md
- **Extension and abi3:** `py_extension` is experimental (2.3.0);
  `current_py_cc_headers_abi3` exists. nanobind_bazel 3.1.0.bcr.1 has
  `nanobind_extension` and `--@nanobind_bazel//:py-limited-api`; standard
  nanobind builds need cp312 or newer for abi3.
  https://github.com/nicholasjng/nanobind-bazel
- **Testing the built wheel:** no documented recipe found: not confirmed.
- **Several Pythons:** one `pip.parse` per `python_version`, plus
  `python_versions` on tests.
- **Spec:** drop the requirements export; write our own rule for wheel tags and
  repair; tests run against the extension in runfiles, and a wheel-install test
  is our own action.

### 8.5 Linters as cached actions

- **aspect_rules_lint 2.9.1** (2026-09-18, Bazel 7.6.0 or later): C/C++
  clang-tidy or cppcheck; Python ruff, ty, flake8, pylint, bandit, pydoclint;
  shellcheck, buildifier, yamllint, taplo, Vale. Lints are "normal Bazel actions
  ... stored in the Remote Cache". They fail the build with
  `--@aspect_rules_lint//lint:fail_on_violation`, or run as tests through the
  `lint_test(aspect = ...)` factory. clang-tidy takes a binary label, so the
  locked one fits.
  https://github.com/aspect-build/rules_lint/blob/v2.9.1/docs/linting.md
- **bazel_clang_tidy:** not in BCR, active (pushed 2026-11-11), aspect plus
  `--output_groups=report`, no test rule.
  https://github.com/erenon/bazel_clang_tidy
- **rules_mypy 0.41.0:** an aspect; its README warns its mypy caches are large
  outputs. https://github.com/bazel-contrib/rules_mypy
- **IWYU:** `bazel_iwyu` 0.0.4 exists in BCR. `depend_on_what_you_use` 1.3.0
  checks deps against includes and is not IWYU. `layering_check` is the built-in
  alternative.
- **compile_commands.json:** hedron's extractor is not in BCR and was last
  pushed 2025-08-11 (its README says inactivity is "stability, not neglect").
  `kiron1/bazel-compile-commands` is a standalone binary, pushed today.
  `wolfd_bazel_compile_commands` 0.5.2 is in BCR. Which is the maintained
  successor: not confirmed.

### 8.6 Sanitizers, fuzzing, coverage, mutation

- **Sanitizers:** both toolchains define `asan`, `tsan` and `ubsan` features, so
  the pattern is `build:asan --features=asan`. apple_support adds
  `-fno-sanitize-recover=all` and drops `_FORTIFY_SOURCE` under asan.
  toolchains_llvm adds `msan`, Linux only.
- **Fuzzing:** rules_fuzzing 0.8.0 (2026-04-16) supports libFuzzer (Clang 6.0 or
  later) and Honggfuzz with ASan, MSan and UBSan, via
  `--@rules_fuzzing//fuzzing:cc_engine*` configs. The README states no macOS
  support either way; #259 (a macOS Honggfuzz build failure) is open. libFuzzer
  on macOS: not confirmed. https://github.com/bazel-contrib/rules_fuzzing
- **Coverage:** on macOS the official page says the default `GCOV_PREFIX_STRIP`
  "is almost certainly incorrect". Issue #10457 is still open. As of 2026-09-28,
  with Bazel 9.2 and rules_cc 0.2.25,
  `--experimental_generate_llvm_lcov --experimental_use_llvm_covmap` plus
  `--test_env` for `LLVM_COV` and `LLVM_PROFDATA` "works somewhat reliably".
  https://bazel.build/configure/coverage,
  https://github.com/bazelbuild/bazel/issues/10457
- **Mull:** no Bazel source found: not confirmed. The mechanism available is
  `copts = ["-fpass-plugin=$(location ...)"]` with the plugin in
  `additional_compiler_inputs`. https://bazel.build/reference/be/c-cpp
- **Spec:** sanitizers are configs over features; coverage on macOS and Mull
  each need a spike before the spec promises them.

### 8.7 Tiers

- `manual` excludes a target from `...`, `:all` and from `test_suite`s that do
  not list it; it does not affect `query`.
  https://bazel.build/reference/be/common-definitions
- `--test_tag_filters=-deep` filters by custom tag and also governs
  `--build_tests_only`. `--build_tests_only` ignores non-test targets on the
  command line. In 9.3.3 `--build_manual_tests` builds manual tests but does not
  run them.
- **Spec:** put `test --test_tag_filters=-deep,-fuzz` in `.bazelrc` and have
  `test:deep` reset it (later value replacing earlier: not confirmed, verify).
  Use explicit `test_suite`s for tiers; reserve `manual` for targets that must
  not build under `//...`.

### 8.8 Caching

- **Rerun rule** (`--cache_test_results=auto`): a test reruns only if it or its
  dependencies changed, it is tagged `external`, `--runs_per_test` is used, or
  it failed before. `--test_env` values and the toolchain are action inputs.
  `--incompatible_strict_action_env` defaults to true in 9.3.3.
- **Known hole:** "Bazel does not track tools outside the workspace", which
  covers a local LLVM at an absolute path.
  https://bazel.build/versions/9.3.3/remote/caching
- **Disk cache GC:** `--disk_cache=path`. In 9.3.3 the flags are
  `--experimental_disk_cache_gc_max_size`, `_max_age` and `_idle_delay` (default
  5m, since 7.4, runs when the server is idle). At HEAD they lose the
  `experimental_` prefix.
- **GitHub Actions:** `bazel-contrib/setup-bazel@0.19.2` (2026-11-09) has
  `bazelisk-cache`, `disk-cache` (keyed on `BUILD` file contents),
  `repository-cache` (keyed on `MODULE.bazel`), `external-cache` (repositories
  over 10 MB) and `cache-save: false` for pull requests.
  https://github.com/bazel-contrib/setup-bazel
- **Offline:** `bazel vendor --vendor_dir=...` (all, `--repo=`, or targets),
  then build with `--vendor_dir` "without network access". Registry files are
  vendored; `local` and `configure` repositories never are.
  `--lockfile_mode=error` pins resolution. https://bazel.build/external/vendor
- **Spec:** the locked LLVM's identity must be made an input by us; on 9.x write
  the `experimental_` GC names.

### 8.9 macOS

- **Sandbox:** `darwin-sandbox` uses `sandbox-exec`. Actions see only declared
  inputs through a symlink tree, but "processes can still read any file they
  know the absolute path to". Only linux-sandbox is described as isolating the
  network. https://bazel.build/docs/sandboxing
- **Cost:** issue #8230 "Sandbox slowness on OSX" is open since 2019 (one
  report: 60 s against 4 s local; cause is thousands of symlinks per action). A
  March 2026 FSKit proposal (#29165) calls the current sandbox "substantially
  slower than local". `--reuse_sandbox_directories` defaults to true.
  https://github.com/bazelbuild/bazel/issues/8230
- **Frameworks:** the docs give only `linkopts` ("Add these flags to the C++
  linker command"). `-framework Accelerate` there is not confirmed by a doc;
  apple_support itself passes `-framework Foundation` this way.
- **Metal:** rules_apple 5.4.0 has
  `apple_metal_library(srcs, out = "default.metallib", hdrs, copts)`.
  https://github.com/bazelbuild/rules_apple/blob/master/doc/rules-resources.md
- **Spec:** measure sandboxed against local for the 18,000-file action before
  choosing a default; do not count on the sandbox to catch absolute-path reads.

### 8.10 Windows

- The MSVC toolchain's `default_cpp_std` feature sets `/std:c++17`; detection
  knows VS 2017, 2019, 2022 and 2026. Selecting C++23 (`/std:c++latest` through
  `--cxxopt`, with or without disabling the feature): not confirmed.
  https://github.com/bazelbuild/rules_cc/blob/main/cc/private/toolchain/windows_cc_toolchain_config.bzl
- Bash (MSYS2) is required for `genrule` and `run_shell`, which includes
  rules_foreign_cc. Use a short `--output_user_root` for MSVC path limits.
  Symlinks need Developer Mode. https://bazel.build/configure/windows
- rules_python 2.0.0 requires `--windows_enable_symlinks`; 2.5.2 relaxes the
  symlink privilege.
- toolchains_llvm: a rules_lint doc comment says it "does not support Windows as
  of 06/2024"; current state not confirmed.
- **Spec:** Windows is a separate phase; blockers to prove are C++23 on MSVC,
  bash for the CMake step, and path length.

### 8.11 Reported pain points

- A foreign CMake dependency is all-or-nothing and under-parallelised: #329,
  plus the `rm_rf` in the framework source.
- Toolchain and global flags leak into the foreign build: #965.
- A host ccache breaks sandboxed foreign builds: #981.
- C extensions are still an open request in rules_python (#824, since 2022),
  `py_extension` is experimental, and wheel tags are manual.
  https://github.com/bazel-contrib/rules_python/issues/824
- `uv.lock` support is new and still moving (2.2.0 to 2.5.2 fixes; #4556 open).
- macOS: sandbox cost (#8230) and coverage (#10457).
