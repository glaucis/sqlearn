---
type: architecture
tags: [libraries, dependencies, licences, openblas, bazel, duckdb, review]
summary: "A per-library review of every dependency sqlearn pulls in (vendored DuckDB libraries, submodules, locked tools, Python packages, pinned programs, Bazel rule sets), with a kept/replaced verdict, maintenance and licence notes, and a rationale for building OpenBLAS from its own CMake."
related: [THIRD_PARTY.md, ".gitmodules", tools/pixi.toml, pyproject.toml, tools/checksums.txt, MODULE.bazel, validation/_libraries.py, docs/specs/archived/native-engine-phase-2.md, docs/specs/native-engine-phase-3a.md, docs/specs/native-engine-phase-3b.md, engine/bazel/blas/step.bzl, docs/specs/archived/bazel.md]
mdindex: [type=4ca303, tags=18bb5e, summary=17404b, related=595ebd, qmd=0c6267]
qmd: {metadata: {type: architecture, tags: [libraries, dependencies, licences, openblas, bazel, duckdb, review], archived: false}}
---
# Libraries

The review of every library sqlearn pulls in (Phase 1, step 4, issue #79: the
libraries kept or replaced). Each row is a verdict from the library's use here,
its maintenance (its latest release and its published security advisories,
read from GitHub on 2026-12-02) and its licence (ADR 0066; the licence texts
are in `THIRD_PARTY.md`). `just check local libraries`
(`validation/_libraries.py`) keeps the page whole: a library pulled in with no
row, or a row for one that is gone, fails it, so a new dependency, submodule or
tool cannot arrive without a verdict.

The six tables are the six places a library is named, each headed by its
source and each name spelled as the source spells it. A name two sources hold
(nanobind, duckdb-python) has a row in each table, and the check compares each
table with its own source:

- the rows of `THIRD_PARTY.md`'s two tables: what the wheel compiles in, and
  what builds and tests the C++;
- the paths of `.gitmodules`;
- the tools of `tools/pixi.toml`, the lock's (ADR 0084);
- the packages of `pyproject.toml`'s dependencies and groups;
- the programs `tools/checksums.txt` pins, each by its project's name on
  GitHub (pixi, gitleaks, Bazel, buildtools for buildifier);
- Bazel's rule sets, the `bazel_dep` lines of `MODULE.bazel`.

**Kept or replaced** is the verdict. **Issue** is a dash when nothing is to be
done. No row is a replacement: none of the libraries is unmaintained or has a
licence ADR 0066 refuses, and none whose advisories were read has an open one.
The vendored copies inside DuckDB (about 28, Mbed TLS and cpp-httplib among
them) follow DuckDB's release: DuckDB 2.0.1 pins each version, and reading the
advisories of each is left to the next review. Two were checked on 2026-12-02
from GitHub's published advisories
(`gh api repos/<owner>/<repo>/security-advisories`): cpp-httplib's newest,
patched in 0.51.0, is older than the pinned 0.53.1, and Mbed TLS publishes none
there (its own security pages were not read).

## Swaps made by the review

On 2026-12-02 eight entries left `pyproject.toml`, each imported by nothing
outside `old_python/`, which is never run (ADR 0073): catboost, lightgbm,
optuna, polars and pyarrow from the test group, scikit-learn, sphinx-gallery and
pandas from the docs group (`docs/conf.py` has not loaded sphinx-gallery since
the old Python left). scikit-learn stays in the test group: the validation reads
its version as a reference.

## OpenBLAS: why a submodule built by its own CMake

OpenBLAS (Linux's BLAS, spec §4.3 of
`docs/specs/archived/native-engine-phase-2.md`) is the submodule
`engine/third_party/openblas`, pinned at v0.3.34's commit, and built by its own
CMake in a build of its own, not taken from the lock: OpenBLAS's step,
`//engine/bazel/blas:step` (`engine/bazel/blas/step.bzl`, its arguments in
`step.sh`), one action that runs OpenBLAS's own CMake with the locked CMake and
Ninja over the submodule, by the locked Clang with no launcher and none of our
flags. conda-forge's `libopenblas` (0.3.34, read 2026-12-02) is a shared library
alone, built with threads of its own (pthreads or OpenMP), and needs
libgfortran: the wheel must link it statically and keep DuckDB's threads the
only ones (ADR 0063). Its own CMake, as a separate build rather than added
beside ours, keeps its global settings and its generated headers out of our
build, and its flags its own: no flavour of ours reaches it. The build is double
precision, CBLAS and LAPACK, with no Fortran, so it leaves out the single and
complex kernels. LAPACK (Phase 3a, spec §4.3 of
`docs/specs/native-engine-phase-3a.md`) is the reference LAPACK OpenBLAS
carries, built from the C translation it ships (`C_LAPACK`): a Fortran compiler
would bring libgfortran into the wheel, and OpenBLAS puts its own routines in
place of reference ones where it has them (`dpotrf`, `dgetrf`).

The step hands Bazel its static archive and its two installed headers
(`cblas.h`, `openblas_config.h`), a system include of
`//engine/bazel/blas:openblas`. It has no ccache: Bazel caches its outputs
whole, and a moved pin or tool builds it again. Its CMake cache is an output
too, which `//engine/bazel/blas:openblas_records_test` holds to the step's
arguments, the place's `TARGET` among them. The Python packages Bazel takes
from `uv.lock` (the hub, `rules_python`'s row below) are the host's: Linux
x86-64's or aarch64's wheels on a runner, macOS arm64's on the Mac.

## THIRD_PARTY.md

Most of the first rows are DuckDB's own vendored libraries: sqlearn builds
DuckDB from its submodule unedited (ADR 0061), so each is kept at the version
DuckDB 2.0.1 pins, and none can be replaced without editing DuckDB.

| Library | Kept or replaced | Why | Issue |
| --- | --- | --- | --- |
| DuckDB | Kept | The engine every computation runs in, built from source at a pinned release (ADR 0060, 0061); v2.0.1 of 2026-11-20 is the latest, and the 3 published advisories were all patched before it. | — |
| Unicode CLDR 48 and UCD 17.0.0 data, Unicode's time zone data (IANA 2026f), in DuckDB's icu extension | Kept | Data of DuckDB's icu extension, one of the four official extensions sqlearn builds in; moves with DuckDB. | — |
| duckdb-python | Kept | DuckDB's own Python module, the base of sqlearn's one binary (ADR 0061); v2.0.1 of 2026-11-20, the latest, no advisories. | — |
| Brotli | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); Parquet's compression. | — |
| concurrentqueue | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its task queue. | — |
| fast_float | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); string-to-float parsing. | — |
| FastPFor | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); integer compression for Parquet. | — |
| {fmt} | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); formatting. Only DuckDB's 6.1.2 builds; not ours to bump. | — |
| FSST | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); string compression. | — |
| cpp-httplib | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its HTTP client, which sqlearn's DuckDB never uses to download anything (ADR 0006, 0061). | — |
| HyperLogLog, with Redis's sds | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); approximate distinct counts. | — |
| jemalloc | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its allocator on Linux, as in the official wheels. | — |
| jaro_winkler | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); string-distance functions. | — |
| LZ4 | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); compression. | — |
| Mbed TLS | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its TLS and hashing, taken under Apache-2.0 (ADR 0066). | — |
| miniz | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); zlib-style compression. | — |
| Apache Parquet's Thrift definitions | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); the Parquet file format's metadata. | — |
| PCG random | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its random numbers. | — |
| pdqsort | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its sort. | — |
| RE2 | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); regular expressions. | — |
| ska_sort | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its radix sort. | — |
| SkipList | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); window and quantile functions. | — |
| Snappy | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); Parquet's compression. | — |
| t-digest | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); approximate quantiles. | — |
| Apache Thrift (C++ library) | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); reads Parquet's metadata. | — |
| utf8proc | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); Unicode text handling. | — |
| vergesort | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its sort. | — |
| yyjson | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); its JSON parser. | — |
| Zstandard | Kept | DuckDB's own vendored copy, built unedited with it (ADR 0061); compression, taken under BSD-3-Clause (ADR 0066). | — |
| nanobind | Kept | The Python bindings' base (ADR 0070): the stable-ABI wheel needs it and nothing else is as thin; v3.1.0 of 2026-09-18 is the latest tag, no advisories. | — |
| robin-map (nanobind's) | Kept | nanobind's own hash map, compiled with it; moves only when nanobind does. | — |
| NumPy's C headers | Kept | A build input alone, for duckdb-python's `src/numpy` objects (ADR 0104: numpy itself is not required); numpy 2.5.5 of 2026-11-15 is the latest, pinned in step with uv.lock. | — |
| CPython's C API headers | Kept | The stable ABI's headers, one wheel for 3.12 and up (`wheel.py-api` in pyproject.toml); the interpreter's own, nothing to replace. | — |
| cpptrace, with its libdl symbol back-end | Kept | Names the frames of a crash report without libdwarf, whose LGPL is out (ADR 0065, 0066); v1.0.4, released 2025-07-25, is the latest, pushed to as late as 2026-11-13, no advisories. | — |
| Boost.Math | Kept | The distribution functions' normal, t, chi² and F (spec §4.3 of `docs/specs/native-engine-phase-3b.md`, approach A, Tomas's choice of 2026-12-13; where it missed the 4-ULP bar sqlearn has its own code (ADR 0096); the normal keeps Boost's `erfc` at a double, corrected by a double-double term of sqlearn's, and its `erf_inv` and `erfc_inv` as its quantile's start; chi² keeps only Boost's first guess of the inverse incomplete gamma, which starts its inverses' Newton steps; t keeps Boost's quantile as its inverses' start; F uses none of Boost (its incomplete beta, power terms, asymptotic expansion and inverses are sqlearn's own); and the rational of Boost's erfc, its coefficients copied into `engine/src/dist/erf.cpp`; the float32 kernels of t, chi² and F run Boost's distributions in double at 36 bits of precision, with sqlearn's own log tails and log densities): widely used, its accuracy documented function by function, all four in one set of conventions; header-only and standalone, so no other Boost library comes with it; BSL-1.0 (ADR 0066). boost-1.93.0 of 2026-12-12 is the latest release. | — |
| OpenBLAS | Kept | The BLAS under `sqlearn_gram` and the LAPACK under the linear algebra on Linux (spec §4.3 of `docs/specs/archived/native-engine-phase-2.md` and of `docs/specs/native-engine-phase-3a.md`), static in the module, built from its submodule by OpenBLAS's step (`//engine/bazel/blas:step`): without threads of its own, with its locks, every processor's kernels (`DYNAMIC_ARCH`), double precision, CBLAS and LAPACK from C; v0.3.34 of 2026-07-16 is the latest, no published advisories. | — |
| Reference LAPACK (OpenBLAS's) | Kept | The LAPACK routines OpenBLAS does not replace with its own (`dsyevd`, `dgesvx`, `dgetri`, `dgecon`), OpenBLAS's C translation of them (3.7.0's, its Fortran 3.12.0's) built with it; moves only when OpenBLAS's pin does. | — |
| libstdc++ | Kept | The C++ runtime the locked Clang links on Linux, under the GCC exception (ADR 0066, 0085); the lock's own build. | — |
| libgcc | Kept | The compiler's runtime on Linux, under the GCC exception (ADR 0066, 0085); the lock's own build. | — |
| glibc's start files | Kept | Every Linux binary holds them, under their own permission (ADR 0066); the system's, not ours to choose. | — |
| Catch2 | Kept | The C++ test framework (ADR 0065); v3.16.1 of 2026-10-08 is the latest, no advisories. | — |
| RapidCheck | Kept | Property tests of the C++, with Catch2; no tagged release exists, and the pinned commit 2c3c436 of 2026-10-05 is its newest on master, no advisories. | — |
| nanobench | Kept | The C++ benchmarks' timer (ADR 0072); v4.6.0 of 2026-08-14 is the latest, no advisories. | — |
| Boost.Multiprecision | Kept | Test-only, never linked into the module (`//engine/module:module_map_test` holds it): the distribution functions' exact references, the same Boost.Math distributions at 50 digits on `cpp_bin_float_50` (spec §4.4 of `docs/specs/native-engine-phase-3b.md`, #102's layer 1), seen by `//engine/tests/dist` alone; header-only, standalone with Boost.Config; BSL-1.0. boost-1.93.0 of 2026-12-12, Boost.Math's release. | — |
| Boost.Config | Kept | Test-only: Boost.Multiprecision needs it standalone (Tomas, 2026-12-13), seen by Multiprecision alone; macros and headers, nothing compiled of its own; BSL-1.0. boost-1.93.0, the same release. | — |
| Mull (`@sq_mull`, `engine/bazel/toolchain/mull.bzl`, not a submodule) | Kept | Mutation testing of the C++ groups (ADR 0065), which Apple clang cannot run; 0.39.1 of 2026-11-19 is the latest, no advisories. | — |

## Submodules

| Library | Kept or replaced | Why | Issue |
| --- | --- | --- | --- |
| boost_math | Kept | The distribution functions, as Boost.Math above. | — |
| boost_config | Kept | Boost.Multiprecision's configuration, test-only, as Boost.Config above. | — |
| boost_multiprecision | Kept | The distribution functions' exact references, test-only, as Boost.Multiprecision above. | — |
| catch2 | Kept | The C++ test framework, as Catch2 above. | — |
| cpptrace | Kept | Crash reports' stack frames, as cpptrace above. | — |
| duckdb-python | Kept | The submodule that holds DuckDB itself and the Python module sqlearn builds on (ADR 0061). | — |
| nanobench | Kept | The C++ benchmarks' timer, as nanobench above. | — |
| openblas | Kept | The BLAS under `sqlearn_gram` and the LAPACK under the linear algebra on Linux (spec §4.3 of `docs/specs/archived/native-engine-phase-2.md` and of `docs/specs/native-engine-phase-3a.md`); v0.3.34 of 2026-07-16 is the latest release, pinned by its commit, no published advisories. Why a submodule and not the lock: conda-forge's `libopenblas` has no static archive, is built with its own threads (pthreads or OpenMP) and needs libgfortran (read 2026-12-02). | — |
| rapidcheck | Kept | Property tests of the C++; the same row as RapidCheck above: a pinned commit, the newest on master. | — |

## Locked tools

| Library | Kept or replaced | Why | Issue |
| --- | --- | --- | --- |
| actionlint | Kept | Checks the workflow files (`just check local workflows`); 1.7.12 of 2026-03-30 is the latest release. | — |
| clang | Kept | The compiler under the sanitizers, clang-tidy and Linux's release builds (ADR 0008, 0085); LLVM 23.1.6 is locked, 23.1.7 of 2026-12-02 is out. | — |
| clang-no-conda-cfg | Kept | Stops conda's Clang reading a settings file of the machine (HANDOFF's trap of 2026-12-01); a switch, no code of its own. | — |
| clang-tools | Kept | clang-tidy, clang-format and clangd, of the same LLVM release (ADR 0065). | — |
| clangxx | Kept | The C++ driver of the same locked Clang (ADR 0085). | — |
| cmake | Kept | Builds OpenBLAS's step, its own CMake project, and the test extension of `test_extension` (Bazel builds our C++ and DuckDB); 4.5.1 of 2026-11-19 is the latest release. | — |
| commitlint | Kept | Refuses a commit message without the project's form (commit-msg hook); 21.3.0 of 2026-11-28 is the latest release. | — |
| compiler-rt | Kept | The sanitizers' and fuzzers' runtime, of the same release (ADR 0065). | — |
| compiler-rt23_linux-64 | Kept | The sanitizers' runtime for Linux on x86-64, of the same release. | — |
| compiler-rt23_linux-aarch64 | Kept | The sanitizers' runtime for Linux on arm64, of the same release. | — |
| compiler-rt23_osx-arm64 | Kept | The sanitizers' runtime for macOS on arm64, of the same release. | — |
| include-what-you-use | Kept | Checks each C++ file includes what it uses (`just check local includes`); 0.27 of 2026-10-05 is the latest release. | — |
| libcxx-devel | Kept | LLVM's own C++ library, which the macOS builds under the locked LLVM (the sanitizers, Mull) load through their rpath (validation/_llvm.py); of the same release. | — |
| lld | Kept | The linker of the locked Clang on Linux (ADR 0085), of the same release. | — |
| llvm-tools | Kept | llvm-cov and llvm-profdata, which the C++ coverage gate reads (`//engine:coverage_test`), and llvm-nm and llvm-readelf, which the tests of a binary's symbols read (`@sq_locked_llvm`), of the same release. | — |
| ninja | Kept | The runner under CMake of OpenBLAS's step; 1.13.2 of 2025-11-20 is the latest release, its repository pushed to on 2026-11-28. | — |
| zizmor | Kept | Looks for weaknesses in the workflow files; 1.33.1 of 2026-11-22 is the latest release. | — |

ccache left the lock in part 5 of the build loop (2026-12-12): it kept DuckDB's
CMake step's objects (ADR 0082), and Bazel's caches keep DuckDB's since.

## Python packages

| Library | Kept or replaced | Why | Issue |
| --- | --- | --- | --- |
| abi3audit | Kept | Checks the wheel keeps to the stable ABI (`just build local package`); v0.0.26 of 2026-01-23 is the latest release. | — |
| docutils | Kept | Sphinx's reader and writers; named in the docs group with a floor of 0.23.1, the release that fixed two advisories in 0.22 (GHSA-c3cf-rq9c-2hg9, GHSA-v94f-35v7-v735), so the docs build on Python 3.13 (Sphinx 9.2; 9.1.1, 3.12's last, caps it below 0.23). 0.23.2 is locked. | — |
| gersemi | Kept | Formats the CMake files (`just fmt local engine`); MPL-2.0, development only; 0.29.2 of 2026-10-01 is the latest, and nothing else formats CMake. | — |
| hypothesis | Kept | Property tests of the validation's own code (tests/validation/test__words.py); v6.170.27 of 2026-11-30 is the latest release. | — |
| ipykernel | Kept | Runs the `{code-cell}` blocks of the lessons when the site builds (docs/architecture/writing.md); v7.4.0 of 2026-09-29 is the latest release. | — |
| mpmath | Kept | The exact arithmetic of the validation's cases (validation/_cases.py); 1.4.1 of 2026-03-15 is the latest release. | — |
| mypy | Kept | The second opinion on src/'s types, strict, after ty (`just check local typing`); its latest tag, v2.4.1, is of 2026-10-28. | — |
| myst-nb | Kept | Reads the Markdown notebooks of the site (docs/conf.py); v1.4.0 of 2026-03-02 is the latest release. | — |
| nanobind | Kept | The stub generator's package (`just check local stubs`), pinned exactly at Bazel's version; v3.1.0, the latest tag, see the row above. | — |
| numpy | Kept | Development only (ADR 0104): the tests, the validation's references and the site's examples, and the C headers duckdb-python is built with; 2.5.5 of 2026-11-15 is out, 2.5.4 is the floor. | — |
| numpydoc | Kept | Reads the docstrings' sections for the site and the docstring check, both on Python 3.13 with Sphinx, which it needs; v1.11.0 of 2026-09-15 is the latest release. | — |
| pandas | Kept | A reference the validation's cases run against and whose version they record (validation/_cases.py); 3.1.2 of 2026-11-30 is out. | — |
| polars | Kept | The Python tests read Polars frames as inputs (tests/library/test_inputs_arrow.py), development only; 2.2.0 of 2026-11-24 is the latest release. | #82 |
| pyarrow | Kept | The Python tests read Arrow objects as inputs, and DuckDB reads Polars frames through it (tests/library/test_inputs_arrow.py), development only; 26.0.1 of 2026-11-03 is the latest release, with no Windows arm64 wheel, so those tests are skipped on Windows. | #82 |
| pydata-sphinx-theme | Kept | The site's theme (docs/conf.py); v0.24.0 of 2026-11-02 is the latest release. | — |
| pydoclint | Kept | Compares each docstring with its function's signature (`just check local docstrings`); 0.12.0 of 2026-10-28 is the latest release. | — |
| pytest | Kept | The Python tests' runner; 9.2.0 of 2026-10-27 is the latest release. | — |
| pytest-cov | Kept | Coverage of the Python tests (`just test local coverage`); the latest tag, v7.1.0, is of 2026-03-21. | — |
| pytest-xdist | Kept | The workers of the child pytest of `//engine/bazel/tests/pytest`, which proves a parallel run keeps its folders in the test's own; v3.8.0 of 2025-07-01 is the latest release, its repository pushed to on 2026-12-02. | — |
| ruff | Kept | Formats and lints the Python (`just check local lint`); 0.17.6 of 2026-11-19 is out, 0.17.3 is the floor. | — |
| rumdl | Kept | Formats and lints the Markdown (`just fmt local all`); v0.3.10 of 2026-11-29 is the latest release. | — |
| scikit-learn | Kept | The validation reads its version as a reference (`version("scikit-learn")`, validation/_cases.py; ADR 0016); 1.9.1 of 2026-09-11 is the latest release. Dropped from the docs group. | — |
| setuptools-scm | Kept | Takes the version from git, the one requirement of sqlearn's build backend (`engine/backend/`); pinned at 10.3.4, and its repository pushed to on 2026-11-27. | — |
| sphinx | Kept | Builds the site (ADR 0009) on Python 3.13, which 9.2.0 needs (the docs group, pyproject.toml); v9.2.0 of 2026-10-21 is the latest release. | — |
| sphinxcontrib-bibtex | Kept | The site's bibliography (docs/bibliography.md); the latest tag, 2.7.0, is of 2026-05-06. | — |
| ty | Kept | The fast type checker, first of two (`just check local typing`); 1.0.0 of 2026-12-01 is the latest release. | — |
| typos | Kept | The spelling check of every file (`just check local spelling`); v1.53.0 of 2026-12-01 is the latest release. | — |

## Pinned programs

| Library | Kept or replaced | Why | Issue |
| --- | --- | --- | --- |
| bazel | Kept | The build of the move to Bazel (ADR 0090, `docs/specs/archived/bazel.md`), which builds the C++ and runs every check and test; 9.3.3 of 2026-11-19 is the current long-term release. Its own release binary, which embeds its JDK: conda-forge's package is a wrapper that needs a JDK package and reports 9.3.2. | #106 |
| buildtools | Kept | buildifier formats and lints Bazel's own files (`check_format`, `check_lint` under Bazel, #106); 10.2.0 of 2026-10-28 is the latest release, Apache-2.0, development only. Its own release binary for each place: conda-forge's package is built for `linux-64` alone. | #106 |
| gitleaks | Kept | Looks for secrets in each commit (the pre-commit hook); 8.30.1 is pinned. | — |
| pixi | Kept | Installs what `tools/pixi.lock` names (ADR 0084); 0.85.0 is pinned. | — |

## Bazel's rule sets

The newest version of each in the Bazel Central Registry on 2026-12-03, each
pinned by `MODULE.bazel.lock`; all Apache-2.0, development only. What
rules_python fetches is development only too: the wheel ships no interpreter,
and the packages Bazel takes are those of `uv.lock`, at the versions it names:
nanobind and numpy are the two rows under Python packages
(`//engine/bazel/python:lock_test` holds them), and the Python tests' packages
are development dependencies there.

| Rule set | Version | Why |
| --- | --- | --- |
| rules_cc | 0.2.29 | The C++ rules and the rule-based toolchains (spec §6.2). |
| platforms | 1.1.0 | The constraints a toolchain is chosen by. |
| bazel_skylib | 1.9.2 | Build settings, such as the flavour (spec §6.3). |
| rules_shell | 0.10.0 | Shell tests, for the must-not-compile cases and the canaries. |
| rules_testing | 0.9.0 | Analysis tests of the toolchains' arguments. |
| rules_python | 2.5.2 | Bazel's own Python: its pinned 3.12, 3.13 and 3.14 interpreters (python-build-standalone, PSF licence and the libraries it bundles; 3.12 the default, 3.13 and 3.14 for the Python tests of the full tier, `python_versions` in `engine/bazel/pytest.bzl`), and the packages of `uv.lock` read by `pip.parse`, one hub with each package's wheel for each version and for the machine it runs on (macOS arm64's, Linux x86-64's or aarch64's), at the version the lock names and under its licence: nanobind for duckdb-python's binding and ours, and numpy's C headers for duckdb-python's `src/numpy` objects (`//engine/bazel/python`, spec §6.5); for the Python tests (`//tests:requirements`, spec §6.7) pytest, pyyaml, mpmath, hypothesis, pandas, abi3audit and ruff too, with the 25 packages they depend on in the lock; scikit-learn for the tests that record the results' environment (`//tests/validation`) and those of a model from another library (`//tests/library:test_model`), with scipy, joblib and threadpoolctl; pytest-xdist for the test of a parallel run's report, with execnet; Sphinx and docutils for the test of the site's settings (`//tests/docs:test_conf`), with alabaster, babel, imagesize, jinja2, markupsafe, roman-numerals, snowballstemmer and the six sphinxcontrib packages; for the checks under Bazel (`engine/bazel/checks.bzl`), rumdl, typos and gersemi, numpydoc and pydoclint (with click and docstring-parser-fork), mypy (with ast-serialize, librt, mypy-extensions and pathspec) and ty. |
