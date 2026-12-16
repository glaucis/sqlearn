---
type: task
tags: [linux, wheels, clang, manylinux, ci, packaging, auditwheel, github-actions]
summary: "Archived implementation plan for building the Linux release wheel with the locked Clang on the runner, tagging it with auditwheel and testing it in the manylinux_2_28 image, removing GCC and the cibuildwheel container."
related: [docs/adr/0085-clang-is-linuxs-only-compiler.md, docs/plans/archived/2026-12-01-locked-tools.md, pyproject.toml, tools/images.txt, validation/_manylinux.py, validation/_wheel.py]
mdindex: [type=0ebb42, tags=7357c4, summary=05dec0, related=5677d1, qmd=bf9573]
qmd: {metadata: {type: task, tags: [linux, wheels, clang, manylinux, ci, packaging, auditwheel, github-actions], archived: true}}
---
# The Linux wheel by Clang: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:executing-plans (recommended here) or
> superpowers:subagent-driven-development to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the Linux release wheel is built by the locked Clang, as everything
else on Linux is, and GCC leaves.

**Architecture:** the wheel is built on the runner as macOS's is, tagged by the
manylinux image's own auditwheel, and tried in that image on three Pythons.

**Tech Stack:** GitHub Actions (ubuntu-24.04, ubuntu-24.04-arm), the locked
Clang 23.1.6, the manylinux_2_28 image, Docker on the runner, Python 3.12's
standard library.

**Spec:** [ADR 0085](../../adr/0085-clang-is-linuxs-only-compiler.md), Task 6 of
[the locked tools](2026-12-01-locked-tools.md). Issue #92. No benchmark:
Tomas, 2026-12-01.

## Global Constraints

- A push and a run happen only on Tomas's go-ahead (Task 4).
- The floor stays `manylinux_2_28`; the wheel needs no libstdc++ or libgcc.
- macOS's and Windows's wheels do not change.
- Tasks 1 to 3 land together: between them a Linux wheel would be untagged or
  tried nowhere.
- Messages carry a `Fix:` line. Each task: tests seen failing, deliberate
  breakages, a fresh review, then `just check local all`,
  `just test local python engine sql`, and `just verify local` before "done".
  Commands that depend on each other are joined by `&&`.

## Review Focus

- The wheel links something of the runner's glibc 2.39: refused by its own
  symbols, not by its tag alone (Task 2).
- A release's cold build that falls back to GCC or to a cache: refused (Task 1).
- The wheel's check passes with the checkout's module and not the wheel's: it
  runs away from the checkout, as today (Task 2).
- No network, or no Docker, on a runner: a `Fix:` line, never a wheel that was
  not tried (Task 2).
- A cache layer that nothing reads stays for ever: the cleaning takes the
  manylinux ones (Task 3).

---

### Task 1: Built on the runner

**Files:** modify `.github/workflows/wheels.yml`, `pyproject.toml`,
`engine/cmake/tools.cmake`; tests `tests/checks/test_actions.py`,
`tests/checks/test_tools_by_path.py`, `tests/validation/test__wheel.py`.

The comments that say GCC builds the release until a benchmark go with it
(`tools.cmake`, `engine/CMakeLists.txt`, `pyproject.toml`).

**Produces:** on Linux `wheels.yml` runs `prepare` with its tools, then
`just build local package deep`, as macOS does; `SQ_LINUX_GCC` and
`[tool.cibuildwheel]` are gone.

- [x] **Step 1: failing tests:**
  - `test_the_linux_wheel_is_built_on_the_runner`: no cibuildwheel in
    `wheels.yml`, `tools` true for every place, and the step that builds the
    package with no condition on the system;
  - `test_nothing_asks_for_gcc`: no file outside `docs/` holds `SQ_LINUX_GCC`;
  - `test_a_cold_wheel_restores_nothing_on_linux`: ccache is off in the job's
    environment, and no cache step runs when cold.
- [x] **Step 2:** watch them fail. **Step 3:** implement; `sq_choose_compiler`
      keeps its refusal of a folder made with another toolchain. **Step 4:**
      pass, break, commit `build: compile the linux wheels with clang (#92)`
      (`7a55eff`).
- [x] The review, with Task 3's: eight findings, fixed (2026-12-01).

Differences: `prepare` has no `tools` input at all; `test_nothing_asks_for_gcc`
leaves out Markdown and `validation/tests.json`, the last run's record.

### Task 2: Tagged and tried in manylinux

**Files:** create `validation/_manylinux.py`, `tools/images.txt`; modify
`validation/_wheel.py`, `just/build.just` (`_package-run`); tests
`tests/validation/test__manylinux.py`, `test__wheel.py`.

`auditwheel repair` refuses to start without `patchelf`, which the lock has not,
so it runs where both are: the manylinux image, which also tries the wheel.

**Produces:**

- `tools/images.txt`: a line a processor, with the place and the image by its
  digest (the name, `@sha256:` and 64 hex), read from cibuildwheel 4.3.5's own
  pins, so that the image is the one used today.
- `newest_glibc(symbols: str) -> tuple[int, int]`, of
  `readelf --dyn-syms --wide`.
- `repair(wheel: Path, image: str, out: Path) -> Path`:
  `auditwheel repair --plat manylinux_2_28_<arch> --only-plat` in the image,
  with `--network none`.
- `tried(wheel: Path, image: str) -> list[str]`: for CPython 3.12, 3.13 and 3.14
  of the image, the wheel and numpy installed from a folder filled beforehand,
  then with `--network none`: `_wheel.SMOKE`, a query, an error caught as
  `duckdb.Error`.

- [x] **Step 1: failing tests:** `test_a_wheel_above_glibc_2_28_is_refused`
      (2.27 and 2.28 pass, 2.29 and 2.34 are named with their symbol and a
      `Fix:` line), `test_glibc_versions_are_numbers` (2.9 is older than 2.28),
      `test_each_linux_wheel_is_tried_in_manylinux_2_28` (each of the three
      Pythons, and one that fails fails the wheel),
      `test_the_image_is_named_by_its_digest` (a tag alone is refused),
      `test_nothing_in_the_image_reaches_the_network`,
      `test_the_repaired_wheel_has_the_one_tag` (`manylinux_2_28_<arch>` alone).
- [x] **Step 2:** watch them fail; Docker is faked on the `PATH`, as it is not
      used on the Mac. **Step 3:** implement; `_package-run` calls it on Linux,
      before the wheel's and the licences' checks. **Step 4:** pass, break,
      commit `build: try the linux wheels in manylinux (#92)` (`657d2b9`).
- [x] The review, with Task 3's: eight findings, fixed (2026-12-01).
      **Nothing of it has run with a real Docker, image or Linux wheel.**

Differences: numpy is fetched by `uv.lock`'s own address and SHA-256 (curl),
since `uv export` names the digests of every wheel and downloads none; a library
in the wheel may need glibc's own alone (the plan: no libstdc++ or libgcc), and
a `GLIBC_` version that is no number is refused; the repaired wheel is read
again, its WHEEL file too; a trial that does not print the version, Python and
glibc it ran on is a failure, whatever its exit; the image is pulled once, by
its digest, and every container is `--pull never`, as this user. `_package-run`
asks `uname`, which a test can fake. Found on the way and mended:
`validation/_wheel.py` took a check that died without a word (a module that
crashes on import) as a pass.

### Task 3: What the container left

**Files:** delete `validation/linux_ccache.sh`; modify
`validation/_build_cache.py` (`container`), `validation/_github_caches.py`,
`just/runner.just` (`SQ_TOOLCHAIN`, `stores container`),
`.github/actions/cache-restore/action.yml` (`toolchain`),
`docs/architecture/stores.md`, `setup.md`, `crash-reports.md`; their tests.

- [x] **Step 1: failing tests:** the wheel's job takes its place's DuckDB layer
      and does not fill it (`fills` is the `proof` machine's alone), and
      `duckdb-manylinux-*` layers are deleted by the cleaning once no job names
      them.
- [x] **Step 2 to 4:** watch, implement, pass, break, commit `build: remove the
      wheels' container (#92)` (`54aead7`).
- [x] The review, with Task 3's: eight findings, fixed (2026-12-01).

Difference: the cleaning deletes a DuckDB layer of any place the table does not
have, not manylinux's alone.

### Task 4: The run, and the end

- [x] **Step 1: stop and ask**, then `just build linux package`. Both maps are
      read: each piece from outside the build is in a row of `THIRD_PARTY.md`,
      on arm64 too, whose map nobody has looked into.
- [x] **Step 2:** both wheels are installed and tried on the runner's own Ubuntu
      24.04, with the network cut.
- [x] **Step 3:** the GCC cases of `test_presets.py` and manylinux's GCC in
      `THIRD_PARTY.md` and `NOTICE` go; ADR 0085's status, the spec's §3.8,
      `CLAUDE.md`, the plan of the locked tools and `HANDOFF.md` say that it is
      built. GCC 14's limit on `std::mdspan` and `std::flat_map` goes from the
      spec: that this allows their use is said to Tomas, and is his to rule on.
- [x] **Step 4:** commit `docs: clang builds the linux release (#92)`; this plan
      is archived with it, and the branches' deletion is asked.

Run on 2026-12-01: 46761090785 (arm64) and 46761086217 (x64), both green the
first time. Each needs glibc 2.25 at most and glibc's libraries alone; every
piece from outside the build is in a row; both maps match the shipped module's
addresses. Difference: on Ubuntu 24.04 the wheel's own check ran with the
network, and with it cut only in the image.
