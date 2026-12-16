---
type: note
tags: [licences, third-party, dependencies, compliance, duckdb, wheel, spdx]
summary: "Inventory of every third-party library compiled into sqlearn's wheel (and dev-only ones), with versions, SPDX licences, licence text locations and SHA-256 pins, checked by a build-time validation against ADR 0066."
related: [engine/duckdb-python/external/duckdb/LICENSE, engine/duckdb-python/LICENSE, engine/third_party/cpptrace/LICENSE, engine/third_party/boost_math/LICENSE, engine/third_party/openblas/LICENSE, engine/third_party/openblas/lapack-netlib/LICENSE, engine/third_party/catch2/LICENSE.txt, engine/third_party/rapidcheck/LICENSE.md, engine/third_party/nanobench/LICENSE, engine/third_party/boost_multiprecision/LICENSE, validation/_licences.py, engine/bazel/licences.bzl]
mdindex: [type=edb465, tags=a7c658, summary=fddbbe, related=1a1f8b, qmd=7f855a]
qmd: {metadata: {type: note, tags: [licences, third-party, dependencies, compliance, duckdb, wheel, spdx], archived: false}}
---
# Third-party code

sqlearn's wheel compiles other projects' code into its one binary, `_duckdb`
(DuckDB, its Python module and sqlearn's own C++, built from the submodules
under `engine/`). Each library compiled in is listed here with its version, its
licence as an SPDX expression and its licence text. Each carries a permissive
licence the Open Source Initiative approves, never a copyleft one (ADR 0066);
where a library offers a choice, sqlearn takes the permissive one (zstd:
BSD-3-Clause; mbedtls: Apache-2.0). Three are allowed by name (ADR 0066's
amendment of 2026-12-01): libstdc++ and libgcc, under the GPL with the GCC
Runtime Library Exception, and glibc's start files, under the LGPL with a
permission of their own, whose words are in `NOTICE`
(`AdditionRef-glibc-start-files` is this file's name for it: SPDX's list was not
searched for one). `NOTICE` holds each one's licence text and notices.

`just build local package` (`validation/_licences.py`) checks this file against
the wheel's last build: every source file it compiled and every include
directory it read lies in a library below, in sqlearn's own code or in the
system's SDK; every input of `_duckdb`'s link (`link.txt`) was built in that
build or is the system's; on Linux, every static library and object the linker
took from outside the build (its map, `_duckdb.map`) lies in a library below;
every licence is one ADR 0066 allows; every licence text that is a file has the
SHA-256 the row's last column pins, so a text a submodule bump changed is read
again, and the row's licence set to what it says, before the row passes (a web
page's text has none to pin: a dash); and numpy, the one runtime dependency,
declares licences it allows too (ADR 0066's amendment allows its 0BSD and
CC0-1.0 for numpy alone). A digest pins the licence file alone: a licence stated
only in a library's source headers (Redis's sds in HyperLogLog) is not covered
by it. The paths are those of Bazel's facts of the module (`compiled.txt` and
`link.txt`, `engine/bazel/licences.bzl`): `<build>` is Bazel's output folder,
and a path holding `*` is a pattern for a directory outside the repository, such
as the build environment's `site-packages`.

## Compiled into the wheel

| Library | Version | Licence | Licence text | Compiled from | Licence text's SHA-256 |
| --- | --- | --- | --- | --- | --- |
| DuckDB | 2.0.1 (`8d78114e90`) | MIT | [LICENSE](engine/duckdb-python/external/duckdb/LICENSE) | `engine/duckdb-python/external/duckdb/src` `engine/duckdb-python/external/duckdb/extension/core_functions` `engine/duckdb-python/external/duckdb/extension/json` `engine/duckdb-python/external/duckdb/extension/parquet` `engine/duckdb-python/external/duckdb/extension/icu` `engine/duckdb-python/external/duckdb/extension/loader` `<build>/engine/duckdb-python/duckdb_core_*` `<build>/engine/duckdb-python/core_functions_*` `<build>/engine/duckdb-python/json_*` `<build>/engine/duckdb-python/parquet_*` `<build>/engine/duckdb-python/icu_*` `<build>/engine/extension/sqlearn_describe.c` `<build>/engine/module/registration_loader.c` | 075c33400ffcb0c586dd106a029d3e733e9da3693f8fcb9cebfc651c8a2f14e3 |
| Unicode CLDR 48 and UCD 17.0.0 data, Unicode's time zone data (IANA 2026f), in DuckDB's icu extension | DuckDB 2.0.1's | Unicode-3.0 | [Unicode License v3](https://www.unicode.org/license.txt) | `engine/duckdb-python/external/duckdb/extension/icu/collation/generated` `engine/duckdb-python/external/duckdb/extension/icu/datetime/generated` | — |
| duckdb-python | 2.0.1 (`de8eed7`) | MIT | [LICENSE](engine/duckdb-python/LICENSE) | `engine/duckdb-python/src` | 075c33400ffcb0c586dd106a029d3e733e9da3693f8fcb9cebfc651c8a2f14e3 |
| Brotli | 1.1.0 | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/brotli/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/brotli` | 3d180008e36922a4e8daec11c34c7af264fed5962d07924aea928c38e8663c94 |
| concurrentqueue | DuckDB 2.0.1's | (BSD-2-Clause OR BSL-1.0) AND Zlib | [LICENSE](engine/duckdb-python/external/duckdb/third_party/concurrentqueue/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/concurrentqueue` | eaf0df40f77e929cd83cd4485de2bdf806c7908db84a52007a700588f6566331 |
| fast_float | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/fast_float/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/fast_float` | 23f18e03dc49df91622fe2a76176497404e46ced8a715d9d2b67a7446571cca3 |
| FastPFor | DuckDB 2.0.1's | Apache-2.0 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/fastpforlib/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/fastpforlib` | 9ff562631a04b8cb1030c53fdf461bd749c9af0655d86e4f17eb270e935a7fe2 |
| {fmt} | 6.1.2 | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/fmt/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/fmt` | 825c9324e70f8c839c8ba910543dd4a7daee243b86ef960594c11381a19980b8 |
| FSST | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/fsst/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/fsst` | 20e9c14ff437a73a6e2b105f1b5aaf9ef24a84d962741c0ab01d04b4910294ab |
| cpp-httplib | 0.53.1 | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/httplib/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/httplib` | 4b45cbe16d7b71b89ae6127e26e0d90a029198ca5e958ad8e3d0b8bbed364d8b |
| HyperLogLog, with Redis's sds | DuckDB 2.0.1's | MIT AND BSD-3-Clause | [LICENSE](engine/duckdb-python/external/duckdb/third_party/hyperloglog/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/hyperloglog` | 3a3fcdbaecbeb1e7dea97843961100c637766e59de4674fed809760283b716e1 |
| jemalloc | DuckDB 2.0.1's (5.3.0-196, `a25b9b8`) | BSD-2-Clause | [LICENSE](engine/duckdb-python/external/duckdb/third_party/jemalloc/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/jemalloc` | 94aa2caa98c25d942f58b956c71dba6a99ff98fc3a31cbc669fe2a4cd0268b53 |
| jaro_winkler | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/jaro_winkler/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/jaro_winkler` | 077815ffd10f0677d060e9d5c0059592d28c41d1e9985c848435e0ea17ea06c3 |
| LZ4 | 1.9.4 | BSD-2-Clause | [LICENSE](engine/duckdb-python/external/duckdb/third_party/lz4/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/lz4` | 99b8d2d8011d1ce548c5aaf3270c6bee014507fa821c4f9a7e300a9e11015db7 |
| Mbed TLS | 3.6.7 | Apache-2.0 OR GPL-2.0-or-later | [LICENSE](engine/duckdb-python/external/duckdb/third_party/mbedtls/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/mbedtls` | 9b405ef4c89342f5eae1dd828882f931747f71001cfba7d114801039b52ad09b |
| miniz | 10.0.3 | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/miniz/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/miniz` | 0115478d567121238cf6cc1c0c361926cf07a49d9e4c9e66da97fac6a01646b3 |
| Apache Parquet's Thrift definitions | DuckDB 2.0.1's | Apache-2.0 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/parquet/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/parquet` | 70b6a7d630fae9f49643f9b16bee42a2feda68301f9c14470e7fb5ad0599bb9f |
| PCG random | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/pcg/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/pcg` | 3febf788fd814bf1f350db169bdc51b28ff7e7596ff1f09cc0181e4fde42b480 |
| pdqsort | DuckDB 2.0.1's | Zlib | [LICENSE](engine/duckdb-python/external/duckdb/third_party/pdqsort/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/pdqsort` | 323fc18e35fcf058d69d684022ef844f206cb8fefb2bac1298fa1767e0b9ae38 |
| RE2 | DuckDB 2.0.1's | BSD-3-Clause | [LICENSE](engine/duckdb-python/external/duckdb/third_party/re2/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/re2` | 6040cda75d90b1738292a631d89934c411ef7ffd543c4d6a1b7edfc8edf29449 |
| ska_sort | DuckDB 2.0.1's | BSL-1.0 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/ska_sort/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/ska_sort` | 3c3a838f6ac2201bb8255b374fad34e3e1de07940c3acdc09e661e118fb75078 |
| SkipList | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/skiplist/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/skiplist` | 3b9cac57dbb2d7ec76298cb0d33afe12f891e1d0dbb38ff17993a14f3480ee7c |
| Snappy | 1.2.1 | BSD-3-Clause | [LICENSE](engine/duckdb-python/external/duckdb/third_party/snappy/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/snappy` | 55172044f7e241207117448a4d9d6ba1d0925c8ad66b5d4c08c70adfa9cc3de6 |
| t-digest | DuckDB 2.0.1's | Apache-2.0 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/tdigest/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/tdigest` | 43070e2d4e532684de521b885f385d0841030efa2b1a20bafb76133a5e1379c1 |
| Apache Thrift (C++ library) | DuckDB 2.0.1's | Apache-2.0 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/thrift/thrift/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/thrift` | 23df881cec3192d1f4474633c14eb2ec30a45b84f8daeb82b9de5d2bd3ac8218 |
| utf8proc | 2.9.0 | MIT AND Unicode-DFS-2015 | [LICENSE](engine/duckdb-python/external/duckdb/third_party/utf8proc/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/utf8proc` | fbc720fcc90fb44396985646f67e4d19be03e0c0539f7138ed9dc6efba49dc49 |
| vergesort | DuckDB 2.0.1's | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/vergesort/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/vergesort` | 12dd392860ea2a3633bce5f33d7eebd4308a7e3386b4372260e5e72be7a64033 |
| yyjson | 0.9.0 | MIT | [LICENSE](engine/duckdb-python/external/duckdb/third_party/yyjson/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/yyjson` | 734d7fb3eb56f0a04e6b7ab0c5d3634624a8bfaa2acc87a2c03a029b20868cf8 |
| Zstandard | 1.5.6 | BSD-3-Clause OR GPL-2.0-only | [LICENSE](engine/duckdb-python/external/duckdb/third_party/zstd/LICENSE) | `engine/duckdb-python/external/duckdb/third_party/zstd` | 8b7bc50ec3ecee27224e17d4d316a939fa2ddda9c88e0ddc2f059ce432edbfb9 |
| nanobind | 3.1.0 | BSD-3-Clause | [LICENSE](https://github.com/wjakob/nanobind/blob/v3.1.0/LICENSE) | `*/site-packages/nanobind` | — |
| robin-map (nanobind's) | 1.4.0 | MIT | [LICENSE](https://github.com/Tessil/robin-map/blob/v1.4.0/LICENSE) | `*/site-packages/nanobind/ext/robin_map` | — |
| NumPy's C headers | 2.5.4 | BSD-3-Clause | [LICENSE.txt](https://github.com/numpy/numpy/blob/v2.5.4/LICENSE.txt) | `*/site-packages/numpy` | — |
| CPython's C API headers | 3.12 (the stable ABI) | PSF-2.0 | [LICENSE](https://docs.python.org/3/license.html) | `*/include/python3.*` `python_3_12_aarch64-apple-darwin/include` `python_3_12_x86_64-unknown-linux-gnu/include` `python_3_12_aarch64-unknown-linux-gnu/include` | — |
| cpptrace, with its libdl symbol back-end | 1.0.4 (`3db8da8`) | MIT | [LICENSE](engine/third_party/cpptrace/LICENSE) | `engine/third_party/cpptrace` `<build>/engine/third_party/cpptrace` | 8ac69cb836d165edd51212074441c1794b1f6712783d59014b773eeed133d4d3 |
| Boost.Math | 1.93.0 (`fc7881c`) | BSL-1.0 | [LICENSE](engine/third_party/boost_math/LICENSE) | `engine/third_party/boost_math/include` | c9bff75738922193e67fa726fa225535870d2aa1059f91452c411736284ad566 |
| OpenBLAS | 0.3.34 (`e016600`; Linux alone) | BSD-3-Clause | [LICENSE](engine/third_party/openblas/LICENSE) | `engine/third_party/openblas` `<build>/engine/bazel/blas/include/openblas` | 190b5a9c8d9723fe958ad33916bd7346d96fab3c5ea90832bb02d854f620fcff |
| Reference LAPACK (OpenBLAS's) | the C translation OpenBLAS 0.3.34's `lapack-netlib` ships, of several versions (3.7.0's for the routines called; its Fortran 3.12.0's); Linux alone | BSD-3-Clause | [LICENSE](engine/third_party/openblas/lapack-netlib/LICENSE) | `engine/third_party/openblas/lapack-netlib` | 978539245c405775bf347b1256c36df4daf8b69a64b099e94b1d53742201621e |
| libstdc++ | 16.2.0 (conda-forge's, which the locked Clang links; Linux alone) | GPL-3.0-or-later WITH GCC-exception-3.1 | [COPYING.RUNTIME](https://gcc.gnu.org/git/?p=gcc.git;a=blob;f=COPYING.RUNTIME;hb=releases/gcc-16.2.0) | `*/libstdc++.a` | — |
| libgcc | 16.2.0 (conda-forge's, which the locked Clang links; Linux alone) | GPL-3.0-or-later WITH GCC-exception-3.1 | [COPYING.RUNTIME](https://gcc.gnu.org/git/?p=gcc.git;a=blob;f=COPYING.RUNTIME;hb=releases/gcc-16.2.0) | `*/libgcc.a`, `*/libgcc_eh.a`, `*/crtbegin*.o`, `*/crtend*.o` | — |
| glibc's start files | 2.28 (conda-forge's, which the locked Clang links; Linux alone) | LGPL-2.1-or-later WITH AdditionRef-glibc-start-files | [crti.S](https://github.com/bminor/glibc/blob/glibc-2.28/sysdeps/x86_64/crti.S) | `*/crti.o`, `*/crtn.o`, `*/libc_nonshared.a` | — |

Notes:

- **Under Bazel** (`engine/bazel/licences.bzl`) the places are named as
  Bazel builds them. DuckDB's static-extension describe file and loader are
  rendered from DuckDB's templates (`extension/loader/*.c.in`, MIT) into
  `<build>/engine/extension/sqlearn_describe.c` and
  `<build>/engine/module/registration_loader.c`. DuckDB itself is compiled
  by Bazel: what Bazel generates for it in duckdb-python's repository (its
  unity wrappers, its extensions' describe files and version headers, from
  DuckDB's sources and templates) is under `<build>/engine/duckdb-python`,
  one folder or file a library, named for it (`duckdb_core_*`,
  `core_functions_*`, `json_*`, `parquet_*`, `icu_*`), and
  cpptrace's generated version header `<build>/engine/third_party/cpptrace`.
  CPython's headers come from
  rules_python's interpreter, whose include root
  `python_3_12_aarch64-apple-darwin/include` (on Linux
  `python_3_12_x86_64-unknown-linux-gnu/include` and
  `python_3_12_aarch64-unknown-linux-gnu/include`) holds them alone
  (`python3.12/`); the facts place nothing else of that repository.
- **DuckDB's icu extension** no longer builds ICU: it carries its own code
  (DuckDB's, MIT) and tables generated from Unicode's data
  (`extension/icu/README.md`, and the headers of
  `collation/generated/collation_data.cpp` and
  `datetime/generated/tz_data.cpp`). The submodule has no separate licence
  file for that data; the row gives Unicode's licence for its data files.
- **utf8proc's** data (`utf8proc_data.c`) is derived from Unicode's data
  files under Unicode's 1991-2007 terms, whose text matches SPDX's
  Unicode-DFS-2015. ADR 0066's amendment (2026-11-24) counts Unicode's data
  licence as permissive; `validation/_licences.py` allows it for utf8proc's
  row alone.
- **cpptrace** is built with its symbol back-end set to libdl (the system's
  `dladdr`) and, on macOS, its unwinding to the system's libunwind
  (`engine/bazel/third_party/cpptrace.BUILD`). Its default back-end on macOS and
  Linux, libdwarf, is LGPL-2.1 and would be fetched at configure time with zstd;
  neither is configured, fetched or compiled. Of cpptrace's own files, those for
  libdwarf compile to nothing without it.
- **Boost.Math** is header-only, used in standalone mode
  (`BOOST_MATH_STANDALONE`), so no other Boost library comes with it: the
  distribution functions (`engine/src/dist`) compile its templates with our
  flags, through one policy of ours (`engine/src/dist/policy.hpp`). It enters
  the wheel with their SQL functions (Phase 3b, #81), on every place, Windows
  included.
- **OpenBLAS** is compiled into the Linux wheels alone, the BLAS under
  `sqlearn_gram` and the LAPACK under the linear algebra (macOS has Accelerate,
  the system's). Its own CMake builds it from the submodule in a build of its
  own (`engine/bazel/blas/step.sh`): a static
  archive of its BLAS, CBLAS and LAPACK in double precision, without Fortran or
  threads of its own, with every processor's kernels. Its objects are therefore
  not in the wheel build's compile database: the check sees its headers'
  directory, which our `raw/blas.cpp` reads, and its archive, built inside the
  build. Under Bazel its own step builds it the same way and installs its
  headers into `<build>/engine/bazel/blas/include/openblas` (`cblas.h`,
  the generated `openblas_config.h` among them), OpenBLAS's own. Its code
  derives from GotoBLAS2, whose notice
  (`GotoBLAS_00License.txt`, the University of Texas at Austin's, BSD-3-Clause
  too) stands in `NOTICE` beside OpenBLAS's.
- **Reference LAPACK** is the copy OpenBLAS carries in `lapack-netlib`, built
  from the C translation it ships (`C_LAPACK`), not Fortran: its routines are
  in the same archive, OpenBLAS's own in place of some (`dpotrf`, `dgetrf`,
  among others). It moves only when OpenBLAS's pin does. Its text is
  BSD-3-Clause's with one paragraph more, a disclaimer of any assurance about
  patents that adds no condition (SPDX names that text BSD-3-Clause-Open-MPI).
  The row says BSD-3-Clause: the exact identifier is a term outside ADR 0066's
  list, which `validation/_licences.py` takes only by an amendment of that ADR
  (`ALLOWED_FOR`), Tomas's to make.
- **libstdc++ and libgcc** are the lock's (`tools/pixi.lock`), linked into the
  Linux module by the locked Clang (ADR 0085): all that it uses of them.
  libstdc++ itself holds Ryu (in `floating_to_chars.o`, under Apache-2.0 or
  BSL-1.0, taken here under BSL-1.0) and code of the first STL
  (Hewlett-Packard's and Silicon Graphics's notices): all three stand in
  `NOTICE`, read from GCC 16.2.0's source and the arm64 wheel's linker map (run
  46761090785). Its fast_float is in no object that is linked.
- **jemalloc** is compiled into the Linux wheels alone: DuckDB makes it
  its memory allocator on Linux by default (`ENABLE_JEMALLOC`), as in the
  official DuckDB wheels, and never on macOS (Tomas, 2026-11-28).
- **Not compiled in:** DuckDB's `third_party/catch` and `third_party/imdb`
  (its tests) and its other extensions.
- `engine/duckdb-python/external/duckdb/third_party` itself is on
  duckdb-python's include path, as the parent of the libraries above; no
  file includes through it, so it is no library of its own.

## Development only, never shipped

These build or test sqlearn's C++ and are never compiled into the wheel: the
test programs and the benchmarks link them, in Bazel's builds of them alone
(`engine/bazel/group.bzl`, `engine/bench/BUILD.bazel`,
`engine/tests/dist/BUILD.bazel`: Boost.Multiprecision, with the Boost.Config it
needs standalone, for the distribution functions' exact references alone). The
Python tools of development (ruff, gersemi and the rest) are in `uv.lock`'s
development groups, not here.

| Library | Version | Licence | Licence text |
| --- | --- | --- | --- |
| Catch2 | 3.16.1 | BSL-1.0 | [LICENSE.txt](engine/third_party/catch2/LICENSE.txt) |
| RapidCheck | commit `2c3c436` (no tags) | BSD-2-Clause | [LICENSE.md](engine/third_party/rapidcheck/LICENSE.md) |
| nanobench | 4.6.0 | MIT | [LICENSE](engine/third_party/nanobench/LICENSE) |
| Boost.Multiprecision | 1.93.0 (`a585504`) | BSL-1.0 | [LICENSE](engine/third_party/boost_multiprecision/LICENSE) |
| Boost.Config | 1.93.0 (`369d933`) | BSL-1.0 | [LICENSE_1_0.txt](https://www.boost.org/LICENSE_1_0.txt) (its files' headers name it; the submodule has no licence file) |
| Mull (`@sq_mull`, `engine/bazel/toolchain/mull.bzl`, not a submodule) | 0.39.1 | Apache-2.0 | [LICENSE](https://github.com/mull-project/mull/blob/0.39.1/LICENSE) |
