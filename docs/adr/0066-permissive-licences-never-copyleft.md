---
type: adr
tags: [licensing, permissive, copyleft, dependencies, duckdb, third-party, notice]
summary: "Decides that runtime dependencies may carry any OSI-approved permissive licence but never copyleft, with amendments allowing Unicode data, and libstdc++, libgcc and glibc's start files by name."
related: [docs/specs/native-engine.md, docs/adr/0004-apache-2-licence.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0104-the-hand-overs-in-cpp.md]
mdindex: [type=0fc814, tags=c4366e, qmd=dc565f, summary=707166, related=707c47]
qmd: {metadata: {type: adr, tags: [licensing, permissive, copyleft, dependencies, duckdb, third-party, notice], archived: false}}
---
# 0066: Permissive licences, never copyleft

Status: accepted (2026-11-21). Decided by Tomas on 2026-11-21 with the
[native engine spec](../specs/native-engine.md) (§3.7).
Amends [ADR 0004](0004-apache-2-licence.md). Amended by Tomas
(2026-11-24): Unicode's data licence counts as permissive; numpy's 0BSD and
CC0-1.0 were allowed for numpy alone until numpy left the runtime (below).
Amended by Tomas (2026-12-01): libstdc++, libgcc and glibc's start
files are allowed by name (below). Amended by
[ADR 0104](0104-the-hand-overs-in-cpp.md) (2026-12-21): numpy has left the
runtime, so its 0BSD and CC0-1.0 are allowed no longer (below).

## Context

[ADR 0004](0004-apache-2-licence.md) allows four licences for runtime
dependencies: MIT, BSD, Apache and PSF. Bundling DuckDB (see
[ADR 0061](0061-sqlearn-ships-its-own-duckdb-build.md)) brings what DuckDB
2.0.0 carries, read from its source package: 26 libraries that ship, plus
ICU. By licence: MIT 13, BSD 6 (jemalloc on Linux only), Apache-2.0 5,
Boost 1, zlib 1. Catch and the IMDB data are test-only.

Three of these sit outside ADR 0004's list: Boost, zlib and Unicode (ICU).
They are as permissive as MIT. Two others offer a choice of licence: zstd
and mbedtls.

Keeping ADR 0004's four licences was considered. It would rule out bundling
DuckDB as it is.

## Decision

- Runtime code may carry any permissive licence the Open Source Initiative
  approves: MIT, BSD, Apache-2.0, PSF, Boost, zlib, Unicode, ISC. Never
  copyleft.
- A library offered under a choice takes the permissive one (zstd: BSD;
  mbedtls: Apache-2.0).
- A third-party file lists every compiled-in library with its version,
  licence and licence text.
- `NOTICE` arrives with the first build that ships third-party code
  (Phase 1). It keeps each library's notices and marks any file sqlearn
  changed, for example code adapted from Sirius (Apache-2.0).

## Consequences

- Phase 1 writes the third-party file and `NOTICE`. It also confirms where
  ICU's source comes from in DuckDB 2.0, and its exact licence.
- A copyleft library, such as GEOS in DuckDB's spatial extension, is never
  compiled in. A user may still install such an extension (ADR 0061).

## Amended (Tomas, 2026-11-24)

- Unicode's data licence (SPDX `Unicode-DFS-2015`, the terms of utf8proc's
  tables inside DuckDB) counts as permissive.
- numpy declares `0BSD` and `CC0-1.0` beside its BSD-3-Clause. Both stay
  allowed for numpy alone until numpy leaves the runtime, after Phase 3, by
  an ADR replacing [ADR 0057](archived/0057-numpy-is-a-runtime-dependency.md).
  It has left (the amendment of 2026-12-21).
- `validation/_licences.py` allows each for those rows alone.

## Amended (Tomas, 2026-12-01)

- **libstdc++ and libgcc are allowed, by name**, under
  `GPL-3.0-or-later WITH GCC-exception-3.1` and nothing else. The GCC Runtime
  Library Exception lets a program hold them and be conveyed under any terms,
  when it was compiled by GCC, or without any work based on GCC, as Clang does.
  sqlearn stays Apache-2.0, and a closed or paid version stays possible. Their
  texts are in `NOTICE`.
- Every other library under the GPL stays refused, with that exception or
  without it.
- The Linux wheel held parts of both before this amendment (found on 2026-12-01
  in the wheel of run 46531698627): the compiler adds them to the link itself,
  and the check read only what `build.ninja` names. It reads the linker's map
  now.
- **glibc's start files are allowed, by name**: `crti.o`, `crtn.o` and what the
  linker takes of `libc_nonshared.a`, inside every Linux binary. Their sources
  (glibc 2.28, read on 2026-12-01) are under the LGPL 2.1 or later and give
  "unlimited permission to link the compiled version of this file with other
  programs, and to distribute those programs without any restriction coming
  from the use of this file".
- `libmvec_nonshared.a` carries no such permission and stays refused. The linker
  opens it and took nothing from it.

## Amended (ADR 0104, 2026-12-21)

- numpy is no runtime dependency, so 0BSD and CC0-1.0 pass for nothing:
  `validation/_licences.py` allows neither, and reads numpy's declared licence
  no longer.
- numpy's C headers, compiled into the wheel by duckdb-python, keep their row in
  `THIRD_PARTY.md`: they are BSD-3-Clause.
