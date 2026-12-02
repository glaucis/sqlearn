# Handoff

Current state of work, maintained by `/handoff`. Git history keeps earlier
versions.

Updated: 2026-12-02 · Branch: `main` · Last commit:
`docs: the locked tools' docs, and the plan archived (#92)` · Last pushed:
`393c710` · Checks: passing (`just verify local` on this Mac; on GitHub,
`766c670`: `just verify everywhere`, run 46779747772, every place and wheel)

Verify with: `just verify local` (`just verify local deep` is the release tier)

## In progress

**The work in hand: the locked tools** (issue #92; ADRs 0084, 0085; the plan
`docs/plans/archived/2026-12-01-locked-tools.md`). **Tasks 1 to 9 are done and
have run on GitHub; Task 10's docs are done**, and its deep proof waits for
Tomas.
**Left, each under "Next up":** `just verify local deep` (Tomas's word) and the
bots' decision, which close #92. Nothing is half done, nothing runs, no agent or
background task is alive (checked 2026-12-02; two stuck waiting loops of a
finished reviewer were stopped).

What the locked tools are, in one paragraph: CMake, Ninja, ccache, LLVM and the
linters came unpinned from Homebrew and apt. Now `tools/pixi.lock` names each
with its checksum; `bash tools/fetch.sh` installs them into `tools/.pixi`, with
links to the chosen ones in `tools/bin`; every `just` command puts `tools/bin`
first on the `PATH` and proves the tools before it runs (`validation/_tools.py`,
0.35 s); on Linux the locked Clang compiles everything, the wheel users install
included. How it was decided, and every trial:
`docs/questions/archived/tool-pinning.md`.

- [verified] **The weekly check (Mondays) and the scan (`scan.yml`) have not run
  since the compilers changed.** The weekly one fetches the tools now (fixed in
  Task 5), untried.
- [assumed] **Task 7 was never tried with a Clang that conda-forge really built
  again** (tests fake it), nor under MSVC.
- [verified] **A small old fault, left:** `just test linux ...` asks GitHub
  about a run it has just started and may take a 404 for the answer; the run
  goes on. Look at `gh run list` before saying a run started or failed.

## Waiting on the user

- **The scratch folder of the session of 2026-12-01 holds 33 GB**:
  `/private/tmp/claude-501/-Users-tomas-coding-glaucis-sqlearn/99f9e56a-2516-4b23-bf67-1c586260086e/scratchpad`.
  Reviewers' copies, mutation runs, the downloaded wheels and their maps, the
  old build folders Task 4 moved there (2.1 GB, `old-builds`), and the site
  built by mistake. Nothing needs them. Delete the folder? A new session has its
  own. (since 2026-12-02)
- **Branches to delete?** `pixi-probe` and `locked-linux` (here and on GitHub),
  `linux-wheel` and `tools-in-records` (here only): all merged or throwaway. The
  older `actions-redesign` and `justfile-rewrite` (here and on GitHub) still
  hold `.idea/` in their history. (since 2026-12-01)
- **`std::mdspan` and `std::flat_map`**: the rule against them came of GCC 14,
  which built the Linux wheels until 2026-12-01. May the C++ use them? Spec §3.8
  of `docs/specs/native-engine-phase-1.md`. (since 2026-12-02)
- **C++26**: the C++23 rule's condition was an agent's, not his; four options
  are before him (`docs/questions/cpp-26.md`). (since 2026-12-01)
- **One decision of the brief**, update pull requests by a bot
  (`docs/questions/sqlearn-complete-setup.md`, A4): Renovate reads pixi's lock,
  Dependabot does not; neither writes `checksums.txt` or `links.txt`. It and
  Tasks 9 and 10 close #92. (since 2026-11-30)
- **The tooling is five times the engine's size and growing**: 14,300 lines in
  `validation/` and 23,100 of Python tests, against 2,800 of C++ (2026-12-02).
  Offered: a review, piece by piece, of what each saves and costs, before more
  is built. (since 2026-12-01)
- **clangd**: `docs/architecture/setup.md` now links `~/.local/bin/clangd` to
  the locked one; this Mac's link still leads to Homebrew's. Relink it? (since
  2026-12-01)
- **uv is held to 0.13 or later, not to one version**, and just to none on the
  Mac: both start everything else, so they are outside the lock. Tighten?
  (since 2026-12-01)
- **This file's size**: he allowed it past the handoff skill's 20,000
  characters. Write that into `CLAUDE.md`? (since 2026-12-01)
- **pixi 0.85.0 from Homebrew**, installed 2026-12-01 at 06:17 by no command of
  ours: his, or an update? Nothing of ours uses it. (since 2026-12-01)
- **The old workflow's scan results** (`release-tier.yml:codeql`) are still on
  GitHub beside the new ones. Two CodeQL alerts stay open on his word:
  cpptrace's `elf.cpp`, lines 94 and 289. (since 2026-12-01)
- **The justfile spec's §7.2**, what the build decided on its own; all but
  `vulnerabilities` is proposed. (since 2026-11-30)
- **bazelisk and Docker on this Mac**: still of use? ADR 0083 took Docker out of
  the plan. (since 2026-11-30)
- **`.DS_Store` in `.gitignore`?** It is ignored in this clone alone. (since
  2026-11-30)
- **Six tests read `build/<this Python's tag>`** and skip on 3.13 and 3.14
  (`tests/engine/test_presets.py`, `test_sanitizers.py`,
  `tests/validation/test__crash_report.py`): switch them to
  `validation._groups.installed_build`? (since 2026-11-29)
- **An LLVM issue for TypeSanitizer's missing `aligned_alloc` hook on macOS**
  (#87): first find which LLVM release has it. (since 2026-11-29)
- **`_GLIBCXX_ASSERTIONS` in every Linux flavour**, release included, the
  agent's call of 2026-11-28 (ADR 0065): his ruling, with step 4's measurement.
- **The first benchmarks, `just bench local all`** (ADR 0081): `bench_buffer`
  and its profile, seconds each, on an idle machine. Awaits his go-ahead.

## Next up

The order recommended. Each task: tests seen failing first, deliberate
breakages, a fresh reviewer before the commit, `just check local all` and
`just test local python engine sql`, then `just verify local`. Pushes and
GitHub runs only on Tomas's word, asked once with what they start and cost
(the runners are free: the repository is public).

1. **DuckDB's macOS layer for Xcode 27.2.** The runner's compiler moved, so
   the next macOS proof on `main` compiles DuckDB cold once (45 minutes on
   2026-12-02) and saves the layer; any whole run does it, on Tomas's word.
2. **`just verify local deep`**, the release proof Task 10 ends with: nothing
   skipped, every Python, an hour or more, on Tomas's word.
3. **The brief's last decision** (bots for updates), with him; it and the deep
   proof close #92.
4. **Phase 1 step 4: the review and the measurements** (spec §3.7 of
   `docs/specs/native-engine-phase-1.md`): the libraries kept or replaced;
   sqlearn's DuckDB build against the official one; the hardened library's
   cost. The last two are benchmarks, each on his go-ahead (ADR 0072).
5. **Then the rewrite's first group**, its plan first, with the comparisons on
   every system (ADR 0016) and `validate` in the selection.

Later, in no order: #89 Windows (stage 3, then 4;
`docs/plans/2026-11-30-windows.md`);
#91 (a cold run compiles DuckDB twice); a sweep, the first since the justfile
rewrite (`just verify local sweep`, up to an hour on every core, on his word);
the module's fingerprint taken once a command (6 to 13 s each type); the long
shell bodies into script files; the tools moved out of `validation/` (Tomas,
2026-11-30, "A then C"); a sandbox around a sweep's checks (ADR 0080: not to be
started until he says so); the first GPU kernel (#84) needs Metal on the runner.

## Dead ends and traps

Earlier ones: `docs/agents/traps.md`. How to answer Tomas:
`docs/agents/working-with-tomas.md`: one plain answer with its reason, then one
question; no lists of options when he needs an answer; say plainly what is built
and what is only planned. He decided Clang for Linux and was asked again: do not
reopen what he has ruled.

- **`just test linux ...` refuses while `validation/tests.json` is refreshed
  and uncommitted**, though it is the checks' own output: look that the run has
  started (`gh run list`) before saying so. (2026-12-01)
- **A failing command chained with `;` lets the next one run**: join dependent
  steps with `&&`. A broken script was pushed so, and once a commit was tried
  after a failed check. (2026-12-01)
- **`just build local all` builds the site into `_site/`**, which git does not
  ignore: the spelling and files checks then fail, and `git add -A` takes it.
  (2026-12-01)
- **A pipeline's `grep` can hide pytest's collection error**: filter for
  `ERROR` too, or read the exit code. A broken test file looked green so.
  (2026-12-01)
- **A reviewer's `until ! pgrep -f <name>` loop matches itself** and never ends.
  Look for alive tasks before handing over. (2026-12-02)
- **The locked `clang` is a 190 KB starter of a 72 MB library**: its version and
  bytes need not move when its package is rebuilt; its packages are what names
  it (`sq_compiler_packages`, `engine/cmake/ccache.cmake`). (2026-12-01)
- **ccache gives a program named `clang++` Clang's options**: a test that puts
  GCC behind that name fails on Linux alone. (2026-12-01)
- **A version's uncommitted date** (`0.1.dev5+g1234.d20261201`) once moved the
  module's fingerprint, and the checks write files themselves: `_groups` cuts
  it now. (2026-12-01)
- **CMake remembers the tools it once found**, and `--fresh` alone does not
  change the objects' commands: look into `build.ninja`, not at the exit code.
  (2026-12-01)
- **uv hands back the wheel it built before**: for a byte comparison, an empty
  `UV_CACHE_DIR` each, `CCACHE_DISABLE=1` and `SETUPTOOLS_SCM_PRETEND_VERSION`.
  (2026-12-01)
- **conda's clang** reads a settings file on Linux even with
  `clang-no-conda-cfg`; release links want `-pthread`; an activated environment
  puts conda's `ld`, `ar` and `ranlib` first: never activate it. (2026-12-01)
- **`auditwheel repair` needs `patchelf`**, which the lock has not: it runs in
  the manylinux image (`validation/_manylinux.py`). (2026-12-01)
- **pixi's record of a link to another package's file holds the SHA-256 of
  nothing**, and pixi writes the folder's path into files: a copied checkout
  runs the first one's tools. (2026-12-01)
- **A mutation run rewrites the files it mutates**: run nothing else on them,
  and give a reviewer a frozen copy (`git clone --no-hardlinks` into the scratch
  folder). (2026-12-01)
- **Background work writes to `tasks/*.output`**: a command that reads "the
  newest" finds its own output. Name the file. (2026-11-30)
- **The pre-commit hook needs the built module**: a worktree without it cannot
  commit; work on a branch of this checkout. (2026-11-30)

## Just finished

- **The locked tools, Task 10: the docs** (this commit). `setup.md` says what
  Homebrew gives (uv, just, libomp) and how a tool's version moves, step by
  step, its links step tried for `osx-arm64`; clangd is the locked one's;
  `testing.md`, `CLAUDE.md`, `.clangd`, the presets' names, the CMake, Python
  and test comments, and spec §3.8's table no longer say Homebrew LLVM. The plan
  and `tool-pinning.md` are archived. (2026-12-02)
- **The locked tools, Task 9: Xcode written down** (`393c710`; on GitHub the
  checks' macOS job ran under Xcode 27.2 and passed its proof, run 46803443194).
  `tools/expected.toml` accepts Xcode build `27B52` (27.2) alone; the proof
  stops any command under another Xcode, or the Command Line Tools alone, with
  its own `Fix:` line, and the accepted builds are part of the tools' word.
  GitHub's image defaults to 27.1 (`27A9275`), so the macOS runner's tools
  recipe sets `DEVELOPER_DIR` to its Xcode 27.2, and stops when the image lacks
  it. Tomas chose 27.2 for both. (2026-12-02)
- **The locked tools, Task 8: the runners' tools cache, built, measured and
  taken out** (`766c670`, then this commit). Its run, `just verify everywhere`
  (46779747772), passed in 52 minutes and refilled DuckDB's layers for the new
  compilers. The cache made each job slower, by 1 to 6 s on Linux and 4 to 14 s
  on macOS (unpacking 228 to 476 MB takes longer than pixi's download) and took
  1.17 GB, so every job fetches the tools afresh again, and the cleaning deletes
  the `tools-` caches. Numbers on #92. (2026-12-02)
- **The locked tools, Task 6: Clang builds the Linux wheel users install**
  (`7a55eff` to `972d9f3`; plan
  `docs/plans/archived/2026-12-01-linux-wheel-by-clang.md`). First real run
  green on both processors (46761090785, 46761086217): glibc 2.25 at most,
  glibc's libraries alone, tried on CPython 3.12 to 3.14 in manylinux_2_28 with
  no network, every outside piece listed, both maps matching the module. The GCC
  container, cibuildwheel and `SQ_LINUX_GCC` are gone. No benchmark: Tomas ruled
  it out (ADR 0085). `NOTICE` now names what libstdc++ itself holds (Ryu, the
  first STL). (2026-12-01)
- **The locked tools, Task 7: a check reruns when a locked tool moves**
  (`542eaf5`, `84c117d`): a pass with other tools records nothing; a Clang
  package built again compiles everything again, ccache included; benchmarks do
  not count the tools. First run on Linux needed one test fixed (`972d9f3`),
  then green on both (46768249154, 46768253341). (2026-12-01)
- **The locked tools, Task 5: Clang alone on Linux** (`44c7c3e`): every preset
  and the module, on libstdc++; Linux fetches and proves its tools. (2026-12-01)
- **The locked tools, Task 4: macOS takes its tools from the lock** (`4edb6f3`).
  (2026-12-01)
