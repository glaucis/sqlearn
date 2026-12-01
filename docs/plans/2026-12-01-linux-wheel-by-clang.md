---
type: plan
tags: [linux, wheel, clang, gcc, benchmark, implementation-plan]
summary: "Task 6 of the locked tools: the benchmark of the Linux wheel by GCC against the one by Clang, Tomas's ruling, and, on his yes, the wheel built by the locked Clang on the runner."
related: [docs/plans/2026-12-01-locked-tools.md, docs/adr/0085-clang-is-linuxs-only-compiler.md, docs/adr/0072-benchmarks-run-on-tomass-go-ahead.md, docs/questions/tool-pinning.md]
---
# The Linux wheel by Clang: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:executing-plans (recommended here) or
> superpowers:subagent-driven-development to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** measure the Linux release wheel built by GCC against one built by the
locked Clang, so that Tomas can rule; on his yes, the release is Clang's.

**Architecture:** Part A (Tasks 1 to 3) builds both wheels from one commit,
times them in turn on the same runner, and ends at a ruling. Part B (Tasks 4 to
7) starts only on his yes: the wheel is built on the runner as macOS's is,
tagged by the manylinux image's own auditwheel, and tried in that image.

**Tech Stack:** GitHub Actions (ubuntu-24.04, ubuntu-24.04-arm), the locked
Clang 23.1.6, cibuildwheel 4.3.5's GCC 14, Docker, Python 3.12's standard
library.

**Spec:** [ADR 0085](../adr/0085-clang-is-linuxs-only-compiler.md), Task 6 of
[the locked tools](2026-12-01-locked-tools.md). Issue #92.

## Global Constraints

- **Three separate go-aheads of Tomas's, none covering another:** the benchmark
  (Task 2), the ruling (Task 3), the run of the built wheel (Task 7). Nothing is
  pushed or started before its own (ADR 0072).
- No measurement on this Mac: macOS alone is built and tested here (ADR 0083).
- The benchmark's branch, `wheel-bench`, never merges. Nothing of it restores or
  saves a cache: the Actions cache is bounded, and both wheels are compiled
  cold.
- The floor stays `manylinux_2_28`; the wheel needs no libstdc++ or libgcc.
- Data is generated in SQL from fixed seeds; nothing is downloaded for it
  (ADR 0053).
- macOS's and Windows's wheels do not change.
- Messages carry a `Fix:` line. Each task: tests seen failing, deliberate
  breakages, a fresh review, then `just check local all`,
  `just test local python engine sql`, and `just verify local` before "done".
  Commands that depend on each other are joined by `&&`.

## Review Focus

- A runner of another processor model, or a noisy neighbour: one job's numbers
  never mix with another's, and a noise band wider than the limit says
  "unclear", not "equal" (Task 1).
- Two wheels that differ in more than the compiler (version, commit, build type,
  extensions): refused before anything is timed (Task 1).
- Answers that differ between the compilers, on arm64 above all: reported with
  their size, never lost behind a speed (Task 1).
- The wheel built on the runner links something of the runner's glibc 2.39:
  refused by its own symbols, not by its tag alone (Task 5).
- A release's cold build that falls back to GCC or to a cache: refused (Task 4).

---

## Part A: the benchmark

### What is put to Tomas

| | |
| --- | --- |
| Question | Is the Clang wheel as fast as the GCC wheel, and are its answers the same? |
| Where | GitHub's runners alone: 4 cores, 16 GB, x64 and arm64. Nothing on his Mac |
| Cost | nothing: the repository is public |
| Size | 2 building jobs (about 40 minutes each, in parallel), then 6 measuring jobs (about 25 minutes each, in parallel): about 70 minutes in all. The times are estimates |
| Pushed | the branch `wheel-bench`, with the commits of local `main` |
| Left behind | the result page; the wheels are kept as artifacts for 7 days |

**What is timed**, on up to 10 million generated rows, the rows of each query
chosen so that it takes about half a second, on 1 thread and on 4. The data is
written once a job as a DuckDB file:

| Name | What it stands for |
| --- | --- |
| `filter` | a scan with arithmetic and a predicate |
| `group_few`, `group_many` | grouping into 10 groups, and into 1 million |
| `join` | a hash join of 10 million rows with 1 million |
| `sort` | a full sort of 10 million rows |
| `window` | a running sum over a partition |
| `text` | `lower`, `like`, `regexp_replace` and `length` of strings |
| `standardise` | mean and deviation of 20 columns, then each centred and scaled: a step's learn and apply |
| `gram` | XᵀX of 20 columns as 210 sums of products |
| `parquet` | 10 million rows written as Parquet with zstd, then read |
| `startup` | a new process, `import sqlearn` and one query |
| `errors` | 2,000 statements that fail and are caught: a C++ exception each |

**How noise is kept out.** Each job installs three wheels: GCC's, the
**same GCC wheel again**, and Clang's. A round runs each once, in a fresh
process and in an order drawn from a fixed seed; there are 20 rounds. The second
GCC wheel must come out equal to the first: how far it does not is the noise,
measured and not assumed. Three jobs on each processor, since GitHub hands out
different machines.

**The rule, fixed before any number is seen** (the agent's proposal; Tomas
rules):

- *Clang is as fast* when, on both processors, all queries together are at most
  3 % slower, and no single query is slower by more than 10 % and its own noise.
- *Clang is slower* when either is passed in two of the three jobs.
- *Unclear* when the noise is above 3 %. Then nothing is concluded, and it is
  said.
- Answers are compared bit for bit. Our own C++ is compiled with contraction off
  (ADR 0071) and DuckDB's is not, so on arm64, which has fused multiply-add in
  its base set, the two compilers may differ in the last digits of float64 sums.
  A difference there is reported with its size in units in the last place; a
  difference in an integer, a string or a row count stops the benchmark as a
  bug.

### Task 1: The harness

**Files:** on the branch `wheel-bench`: create `tools/wheel_bench.py`,
`tests/checks/test_wheel_bench.py`.

**Produces:**

- `QUERIES: dict[str, str]`, the table above.
- `summary(rounds: list[Round]) -> Summary` with `Round = dict[str, dict[str,
  float]]` (arm, query, seconds); `Summary.ratios: dict[str, float]` (the median
  over the rounds of `clang / gcc` in the same round), `Summary.overall: float`
  (their geometric mean), `Summary.noise: dict[str, float]` (the same of
  `gcc_again / gcc`, as a distance from 1) and `Summary.noise_overall: float`.
- `verdict(jobs: dict[str, list[Summary]]) -> Literal["as fast", "slower",
  "unclear"]`, by processor, the rule above.
- `same(gcc: Built, clang: Built) -> list[str]`: what differs beside the
  compiler, with `Built` read from each wheel: version, DuckDB's commit, build
  type, the extensions linked, the processor.
- `ulps(a: float, b: float) -> int`.

- [ ] **Step 1: failing tests**, none of which measures anything:

```python
def rounds(clang: float, again: float = 1.0, queries: int = 12) -> list[Round]:
    names = [f"q{i}" for i in range(queries)]
    arms = {"gcc": 1.0, "gcc_again": again, "clang": clang}
    return [{arm: dict.fromkeys(names, s) for arm, s in arms.items()}] * 20


def jobs(*found: Summary) -> dict[str, list[Summary]]:
    return {"x64": list(found), "arm64": list(found)}


@pytest.mark.parametrize(
    ("clang", "said"),
    [(0.9, "as fast"), (1.0, "as fast"), (1.029, "as fast"), (1.031, "slower")],
)
def test_the_rule_is_three_per_cent(clang, said):
    assert verdict(jobs(*[summary(rounds(clang))] * 3)) == said


def test_one_job_of_three_is_not_enough_to_call_it_slower():
    slow, fast = summary(rounds(1.05)), summary(rounds(1.0))
    assert verdict(jobs(slow, fast, fast)) == "as fast"
    assert verdict(jobs(slow, slow, fast)) == "slower"


def test_noise_above_the_limit_concludes_nothing():
    noisy = summary(rounds(1.0, again=1.04))
    assert verdict(jobs(noisy, noisy, noisy)) == "unclear"


def test_one_slow_processor_is_enough():
    slow, fast = [summary(rounds(1.05))] * 3, [summary(rounds(1.0))] * 3
    assert verdict({"x64": fast, "arm64": slow}) == "slower"


def test_one_query_far_slower_is_not_hidden_by_the_rest():
    found = rounds(1.0)
    found = [{**r, "clang": {**r["clang"], "q0": 1.15}} for r in found]
    assert verdict(jobs(*[summary(found)] * 3)) == "slower"


def test_one_bad_round_moves_no_median():
    found = [*rounds(1.0)[:-1], {**rounds(1.0)[0], "clang": rounds(9.0)[0]["clang"]}]
    assert summary(found).ratios["q0"] == 1.0


def test_ulps_counts_the_steps_between_two_numbers():
    assert ulps(1.0, 1.0) == 0
    assert ulps(1.0, math.nextafter(1.0, 2.0)) == 1
    assert ulps(-0.0, 0.0) == 0
    assert ulps(math.nextafter(0.0, -1.0), math.nextafter(0.0, 1.0)) == 2


@pytest.mark.parametrize("field", ["version", "duckdb", "build_type", "extensions"])
def test_two_wheels_that_differ_in_more_than_the_compiler_are_refused(field):
    other = dataclasses.replace(BUILT, **{field: "another"})
    assert same(BUILT, other) != []
    assert same(BUILT, dataclasses.replace(BUILT, compiler="Clang 23.1.6")) == []


def test_every_query_is_tried_once_and_answers_the_same_twice(tmp_path):
    """On 1,000 rows, with the module built here: it runs, and is no timing."""
    for name in QUERIES:
        assert answer(name, rows=1_000) == answer(name, rows=1_000)
```

- [ ] **Step 2:** run `uv run pytest tests/checks/test_wheel_bench.py`: each
      fails on its assertion, the functions being stubs.
- [ ] **Step 3:** implement. Every query ends in an `ORDER BY` or is an
      aggregate of one row, so that an answer does not depend on the threads'
      order; a float sum that does depend on it (4 threads) is compared on 1
      thread alone. The first run of each query in a process is thrown away. A
      process writes its seconds, its answers, `/proc/cpuinfo`'s model and the
      load before and after as JSON.
- [ ] **Step 4:** pass; break each comparison of `verdict` deliberately: each is
      caught. A fresh review of the statistics, before any number exists.
- [ ] **Step 5:** commit on the branch `bench: time two linux wheels (#92)`.

### Task 2: The runs

**Files:** on the branch: create `.github/workflows/wheel-bench.yml`.

It starts on a push to `wheel-bench` alone, since a workflow started by hand
must be on `main`. Its `build` job, one a processor: GCC's wheel by cibuildwheel
as `wheels.yml` does cold, then Clang's by `bash tools/fetch.sh` and
`just build local package deep` with `CCACHE_DISABLE=1`, both with one
`SETUPTOOLS_SCM_PRETEND_VERSION`. Its `measure` job, three a processor, needs
`build`: the three environments, `same`, then the rounds.

- [ ] **Step 1: stop and ask** for this run, with the table above.
- [ ] **Step 2:** push the branch. `just test linux python engine sanitize` runs
      beside it: the first run of Task 7 of the locked tools on Linux. Any
      failure there is named and fixed before a number is looked at.
- [ ] **Step 3:** GCC's wheel is the proof that `SQ_LINUX_GCC` reaches the
      container (not run since Task 5): `sq.version()` names GCC 14. If it names
      Clang, or the build refuses, stop: that is a fault of Task 5.
- [ ] **Step 4:** each job's JSON, its processor model and its load are
      downloaded. A job whose load was not idle before it started is run again,
      once.

### Task 3: The page and the ruling

**Files:** create `docs/benchmarks/linux-wheel-compilers.md`; modify
`docs/benchmarks/index.md`, `HANDOFF.md`, ADR 0085, the plan.

- [ ] **Step 1:** the page: what was run and the commit, each processor's model,
      a table of each query's ratio with its noise, all together, the answers
      that differ with their size, the sizes of both wheels, the verdict by the
      rule, and what the numbers do not say (GitHub's machines are shared, and
      not a user's). The harness stands in it whole, since its branch goes.
- [ ] **Step 2:** the result in one plain sentence to Tomas, then one question:
      does Clang build the Linux release? A different answer in the last digits
      is put to him as its own question, with an example.
- [ ] **Step 3: his yes:** Part B. **His no:** ADR 0085 is amended (GCC builds
      the release, Clang the rest, and why), Part B is dropped, and this plan is
      archived. **Unclear:** it is said, with what a clearer measurement would
      need.
- [ ] **Step 4:** commit `docs: the linux wheel by gcc and by clang (#92)`.

---

## Part B: the wheel by Clang (only on his yes)

### Task 4: Built on the runner

**Files:** modify `.github/workflows/wheels.yml`, `pyproject.toml`,
`engine/cmake/tools.cmake`; tests `tests/checks/test_actions.py`,
`tests/checks/test_tools_by_path.py`, `tests/validation/test__wheel.py`.

**Produces:** on Linux `wheels.yml` runs `prepare` with its tools, then
`just build local package deep`, as macOS does; `SQ_LINUX_GCC` and
`[tool.cibuildwheel]` are gone.

- [ ] **Step 1: failing tests:**
  - `test_the_linux_wheel_is_built_on_the_runner`: no cibuildwheel in
    `wheels.yml`, `tools` true for every place, and the step that builds the
    package with no condition on the system;
  - `test_nothing_asks_for_gcc`: no file outside `docs/` holds `SQ_LINUX_GCC`;
  - `test_a_cold_wheel_restores_nothing_on_linux`: ccache is off in the job's
    environment, and no cache step runs when cold.
- [ ] **Step 2:** watch them fail. **Step 3:** implement; `sq_choose_compiler`
      keeps its refusal of a folder made with another toolchain. **Step 4:**
      pass, break, review, commit
      `build: compile the linux wheels with clang (#92)`.

### Task 5: Tagged and tried in manylinux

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

- [ ] **Step 1: failing tests:** `test_a_wheel_above_glibc_2_28_is_refused`
      (2.27 and 2.28 pass, 2.29 and 2.34 are named with their symbol and a
      `Fix:` line), `test_glibc_versions_are_numbers` (2.9 is older than 2.28),
      `test_each_linux_wheel_is_tried_in_manylinux_2_28` (each of the three
      Pythons, and one that fails fails the wheel),
      `test_the_image_is_named_by_its_digest` (a tag alone is refused),
      `test_nothing_in_the_image_reaches_the_network`,
      `test_the_repaired_wheel_has_the_one_tag` (`manylinux_2_28_<arch>` alone).
- [ ] **Step 2:** watch them fail; Docker is faked on the `PATH`, as it is not
      used on the Mac. **Step 3:** implement; `_package-run` calls it on Linux,
      before the wheel's and the licences' checks. **Step 4:** pass, break,
      review, commit `build: try the linux wheels in manylinux (#92)`.

### Task 6: What the container left

**Files:** delete `validation/linux_ccache.sh`; modify
`validation/_build_cache.py` (`container`), `validation/_github_caches.py`,
`just/runner.just` (`SQ_TOOLCHAIN`, `stores container`),
`.github/actions/cache-restore/action.yml` (`toolchain`),
`docs/architecture/stores.md`, `setup.md`, `crash-reports.md`; their tests.

- [ ] **Step 1: failing tests:** the wheel's job takes its place's DuckDB layer
      and does not fill it (`fills` is the `proof` machine's alone), and
      `duckdb-manylinux-*` layers are deleted by the cleaning once no job names
      them.
- [ ] **Step 2 to 4:** watch, implement, pass, break, review, commit `build: remove
      the wheels' container (#92)`.

### Task 7: The run, and the end

- [ ] **Step 1: stop and ask**, then `just build linux package`. Both maps are
      read: each piece from outside the build is in a row of `THIRD_PARTY.md`,
      on arm64 too, whose map nobody has looked into.
- [ ] **Step 2:** both wheels are installed and tried on the runner's own Ubuntu
      24.04, with the network cut.
- [ ] **Step 3:** the GCC cases of `test_presets.py` and manylinux's GCC in
      `THIRD_PARTY.md` and `NOTICE` go; ADR 0085's status, the spec's §3.8,
      `CLAUDE.md`, the plan of the locked tools and `HANDOFF.md` say that it is
      built. GCC 14's limit on `std::mdspan` and `std::flat_map` goes from the
      spec: that this allows their use is said to Tomas, and is his to rule on.
- [ ] **Step 4:** commit `docs: clang builds the linux release (#92)`; this plan
      is archived with it, and the branches' deletion is asked.
