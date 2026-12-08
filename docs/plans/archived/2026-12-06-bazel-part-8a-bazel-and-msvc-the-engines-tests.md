---
type: plan
tags: [bazel, build-system, windows, msvc, github-actions, toolchain]
summary: "Plan of part 8a of the move to Bazel, the first half of the Windows trial before part 7: Windows as a place of the build, Bazel's pinned release binary on GitHub's Windows runners, a rule-based MSVC toolchain with no flag of its own, MSVC's flags and the third-party libraries, and the groups' tests in dev, debug and release on Windows x64 and arm64, today's first green stage under Bazel. It holds the constraints, rulings and files both halves share; part 8b follows it on the same branch."
related: [docs/plans/archived/2026-12-03-bazel.md, docs/specs/archived/bazel.md, docs/specs/archived/bazel-inventory.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/plans/archived/2026-12-06-bazel-part-8b-duckdb-the-module-and-the-python-tests.md, docs/plans/2026-11-30-windows.md, docs/specs/windows.md, docs/questions/windows-what-works-and-what-fails.md, docs/adr/0062-apple-silicon-first.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/architecture/stores.md, docs/architecture/testing.md]
---
# The move to Bazel, part 8a: Bazel and MSVC, the engine's tests

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development to implement this plan task by task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Part 8's goal:** the two Windows stages green today under CMake are green
under Bazel on GitHub's Windows runners, before part 7 deletes the CMake build
they use (spec §8, row 8, and its paragraph on part 8's order). The pass mark:
"today's two green stages green under Bazel, or brought to Tomas". Eleven tasks
are past one plan's size, so part 8 is two plans, run one after the other on
the one branch `bazel-part-8`, in one nested session: **this one, 8a** (tasks
1 to 6, the first stage), then
[**8b**](2026-12-06-bazel-part-8b-duckdb-the-module-and-the-python-tests.md)
(tasks 7 to 11, the second stage and the mark). The tasks keep one numbering
across both.

**8a's goal:** Windows x64 and arm64 are places of the build; Bazel comes
from its pinned release binary there; a toolchain of ours runs MSVC with no
flag of its own; `flags.bzl` gives MSVC's flags of today's CMake, line by
line; every group's tests, the canaries and the must-not-compile case MSVC
has run in `dev` (AddressSanitizer), `debug` and `release` on both Windows
places, by change and in `full.sh --place windows`: today's first stage
(`windows-engine`, first green in runs 46337537636 and 46338377901, in its
last form, with the leak check, in run 46355408635) under Bazel.

**Architecture:** the places' one home (`engine/bazel/platforms.bzl`) gains
two Windows settings, and its selects take Windows branches where a caller
gives them, failing elsewhere as today. A repository rule, `@sq_msvc`, runs
Visual Studio's `vcvarsall.bat` for the machine's processor once and hands a
rule-based `cc_toolchain` the tools' paths and their environment; the
toolchain writes MSVC's spelling of Bazel's own arguments and nothing else.
`bazel.yml` takes the places `windows-x64` and `windows-arm64`, with its
Linux-only steps kept to Linux, and its skip check reading
`engine/bazel/skipped_on_windows.txt`.

**Tech stack:** Bazel 9.3.3 (its `windows-x86_64.exe` and
`windows-arm64.exe`), rules_cc 0.2.29's rule-based toolchain rules, MSVC 19.5x
of the runners' Visual Studio (18.12 on 2026-11-30), Git for Windows' bash,
Catch2, RapidCheck and cpptrace (dbghelp, the Windows API) from their
submodules, GitHub's `windows-2025` and `windows-11-arm`.

**Spec:** [the move to Bazel](../../specs/archived/bazel.md), §6.1, §6.2, §6.3,
§6.4, §6.11, §8's row 8 and the paragraph after the table, §9, §10's last line;
[the inventory](../../specs/archived/bazel-inventory.md), §1 (the raw and crash
rows), §1.3 (MSVC's flags), §2 (the Windows column), §8.10; the Windows spec
[`docs/specs/windows.md`](../../specs/windows.md) (§4.1 to §4.8) and its log
[`docs/questions/windows-what-works-and-what-fails.md`](../../questions/windows-what-works-and-what-fails.md);
[the index plan](2026-12-03-bazel.md), "What each later part must settle"
(the part 8 item of §9, "Part 8, from part 4", "from part 5a", "from part 5b",
"from part 6"), the rule on work built early, "Part 4, as built" (how Linux on
GitHub was done), "Waiting on Tomas" (Linux's skip list's size).

The sections below up to "The files" are shared: 8b refers to them and does
not repeat them.

## Global constraints

- Work on the branch `bazel-part-8` of this checkout, cut from `main` at
  `a0cbe1f` or later (part 6 merged). One controller in the checkout
  (`HANDOFF.md`'s trap). The CMake build, its presets, `engine/cmake/`,
  `pyproject.toml`'s build sections, `just/`'s recipes, `tests/conftest.py`,
  the git hooks and the old workflows (`run.yml`, `verify.yml`,
  `wheels.yml`, the `prepare` action's steps) are not changed: part 7 deletes
  what goes. `validation/` and `tests/` change only where a task names the
  file, beside what the old commands use, never in its place.
- Windows is built and tested on GitHub alone (ADR 0083): nothing here runs
  Windows on the Mac, and no step asks for Parallels or Docker. A step that
  needs a run says so with **[GitHub]**. Tomas has authorised, for this part,
  the pushes of `bazel-part-8`, the runs of `bazel.yml` on it that the tasks
  need (its `today` job among them), ADR edits, `just verify local` at the
  end, and the merge into `main` once the pass mark is met and a
  whole-branch review is clean (`HANDOFF.md`, his word of 2026-12-04; the
  index plan's row 8 said "needs his word for the runs", which that word
  gives). #89's own pause, "no Windows runs until then", waited on his
  review of the cache handling (#93, the Windows log's §4.7); #93 is closed,
  and the 2 GB Windows entries it was about are gone from the cache (listed
  2026-12-06). No push to `main` but the merge; no tag, no release, no
  `run.yml`, `verify.yml` or `wheels.yml` run. A scratch commit for a break
  on purpose has a commitlint subject (`test: break ... on purpose (#106)`)
  and is undone by `git revert`, checked exact.
- Runs are started and watched as part 4's were: both Windows places started
  together; the run's id from `gh run list --workflow bazel.yml --branch
  bazel-part-8`, never from `gh workflow run`'s answer (`HANDOFF.md`'s trap:
  it may take a 404); `gh run watch <id> --exit-status --interval 120` in the
  background; a failed run's log read in full
  (`gh run view <id> --log-failed`, then the job's whole log) before another
  starts. **Every Windows round that changes Bazel files runs `bazel build
  --nobuild --keep_going` over the run's patterns first** (task 2's step),
  so one run names every analysis failure, as `ninja -k 0` did for CMake in
  #89's stage 1. After three failed fixes of one problem, stop and rethink
  (`CLAUDE.md`); then, if it still resists, it is the pass mark's question
  (below).
- **The stop rule, the pass mark's second half.** Spec §10: "Windows with MSVC
  cannot be carried. Part 8's trial finds out before anything is deleted."
  When a stage cannot be made green under Bazel without one of the things
  this plan does not allow (a new rule set, a new tool, a new action, an
  edit to a submodule, a change to the CMake build, a flag MSVC's CMake build
  does not give our code, or a test of the stage dropped), the part stops:
  the main session writes under "Waiting on Tomas" in the index plan and in
  `HANDOFF.md` what fails, in which run, what was tried, and the ways on, and
  asks him. A stop is a result of the trial, not a failure of the part.
- Nothing new without Tomas: no new Python package, no new rule set (no
  rules_foreign_cc, no toolchains_msvc, no `rules_cc`'s detected Windows
  toolchain), no new tool and no new action. Bazel's two Windows release
  binaries are the one new pin (task 2), named by the spec (§6.1, "where
  Bazel comes from on Windows"); it is still listed under "Waiting on Tomas".
  Every other Windows tool is today's: MSVC, CMake and Ninja of the image's
  Visual Studio, ccache from `just runner tools`' pinned zip.
- Every new store has its row on `docs/architecture/stores.md` in the commit
  that makes it (ADR 0082): the Windows output root (task 2), Bazel's
  Windows entries in the Actions cache (task 2), DuckDB's ccache on Windows
  (8b).
- No benchmark (ADR 0072), and no `just bench`.
- macOS and Linux stay green. At every commit that touches a Bazel file,
  `tools/bin/bazel test --test_tag_filters=-full //...` on this Mac passes,
  as many as before plus the new ones; a commit that touches a select's
  Linux branch, `bazel.yml` or the toolchains also runs both Linux places by
  change before its task is called done (**[GitHub]**). The old commands
  stay the judge on the Mac (`just check local all`, `just test local
  python`, `just test local engine`).
- Every new `select` on the place comes from `engine/bazel/platforms.bzl`;
  `one_home_test` holds what is written once. Nothing downloads after the
  fetch a task names: builds with `--lockfile_mode=error`, tests with the
  network off where the place allows it. On Windows, with no sandbox
  (ruling 7), "network off" is not enforced for a test: it means the run
  fetches nothing after `bazel.yml`'s fetch step (`--lockfile_mode=error`,
  `--repository_disable_download` on the tests' command once the fetch has
  run), and a test that reaches the network is caught on macOS and Linux,
  whose sandboxes refuse it.
- At a commit: the hook, the tests of what the commit touches, `just fmt
  local all` before it. Commit messages `type: ... (#106)`, the subject and
  each body line at most 72 characters, `#89` named in the body where the
  commit is the port's; no attribution line. British English in prose,
  American spelling in identifiers.
- Every Windows run's id, its commit, result, minutes and the entry's size
  go into a table of "Part 8a, as built" (8b: "Part 8b, as built") in the
  index plan as it ends, as the Windows log's §7 does for CMake.

## Settled before this plan (for 8a and 8b)

Each is the agent's call, his to overrule, with what it rests on and what it
costs if it is wrong. Task 11 copies this list under "Waiting on Tomas". The
first six are the ones he should read first.

1. **The pass mark, read.** "Today's two green stages" are the two stages of
   `docs/plans/2026-11-30-windows.md` that were green on 2026-11-30, as
   `validation/_places.py`'s Windows machine `proof` still names them:
   - **stage 1** (`windows-engine`, first green in runs 46337537636 cold and
     46338377901 warm on `cb7185b`, which had no leak check yet; its last
     green form is the `verify-windows-engine` part of run 46355408635 on
     `145437a`, which is the reference): every group's test program, the
     canaries MSVC has (`asan` in `dev`; `msvc_leak` in `debug`, with the
     debug heap's leak check linked into every test program there, added in
     `7180954` to `0f74d4d`) and the must-not-compile case `conversion` with
     its control, in the presets `release`, `debug` and `dev`
     (AddressSanitizer), on `windows-2025` and `windows-11-arm`;
   - **stage 2** (`windows`, run 46355408635, `145437a`): DuckDB,
     duckdb-python and sqlearn built into the module with MSVC, every C++
     test again, and the Python tests of what `sq.` does and of the build
     that makes it, the tooling's tests skipped as `tests/conftest.py`'s
     `WINDOWS_SKIPPED` names them (50 passed, 816 skipped that day).
     `validation/_places.py`'s Windows machine also runs `check lockfile`
     before them: its Bazel twin is `MODULE.bazel.lock` read with
     `--lockfile_mode=error` on every Windows run, and `uv.lock` read by the
     hub, which refuses a lock that left `pyproject.toml` (part 6's lockfile
     check stays outside Bazel, spec §6.12, and runs on the Mac).

   Under Bazel each stage is green on both places **by change** (`bazel.yml`,
   `tier=change`) and **in the full tier** (`tier=full`, `full.sh --place
   windows`, tasks 6 and 10), with no test of the stage lost: each CTest test
   of run 46355408635 has its Bazel twin or a line saying why it is gone (a
   group added since, gram and linalg, is not built on Windows, as CMake does
   not build it there: `SQ_BLAS` is off). The tree has moved since 2026-11-30
   and no Windows run has been made since the workflows' redesign, so
   today's commands are run on the Windows runner too (`bazel.yml`'s `today`
   job: today's engine tests in task 6, the Python tests in task 10), for the
   lists and the counts; a failure there is written, not fixed, since the
   CMake build is not changed. Rests on: spec §8 row 8; the Windows log's §7.
   Costs: the reference list is read from one run's log, which GitHub keeps
   90 days (until 2027-02-28); task 6 saves it into the index plan first.
2. **Bazel on Windows is its release binary**, `bazel-9.3.3-windows-x86_64.exe`
   and `bazel-9.3.3-windows-arm64.exe` from bazelbuild's GitHub release, each
   pinned by SHA-256 in `tools/checksums.txt` and fetched by
   `tools/fetch.sh`, as on macOS and Linux (spec §6.1); no bazelisk, no
   Chocolatey, not the image's. The processor is read from the registry, as
   `just runner check` reads it (Git's bash is an emulated x64 program on
   `windows-11-arm`, so `uname -m` says `x86_64` there, the Windows log's
   §3.2): an x64 Bazel on the arm64 runner would make the host x64 and
   compile for x64. On Windows `fetch.sh` installs Bazel alone: no pixi
   (`tools/pixi.lock` has no `win-64` or `win-arm64`, ADR 0084: "Windows
   joins when its port resumes"), no gitleaks, no buildifier (no check runs
   on Windows, ruling 9). ADR 0084 gains a line saying so. Costs: one more
   pinned program for two places; a moved Bazel pin moves four lines.
3. **Windows' other tools stay today's and unlocked, their versions in the
   tools' identity.** MSVC, CMake and Ninja are the image's Visual Studio's,
   found with `vswhere` as `just runner msvc` finds them; ccache is
   `just runner tools`' pinned zip (4.14.3, its SHA-256 in
   `just/tools.just`). `@sq_tools_identity` on Windows holds `cl`'s banner,
   Visual Studio's version (`vswhere -property catalog_productDisplayVersion`),
   `cmake --version`, `ninja --version`, `ccache --version` and
   `vcvarsall.bat`'s environment as the toolchain takes it, so a moved image
   reruns everything, as a moved lock does elsewhere. Rests on: today's
   Windows jobs; spec §6.2's last paragraph. Costs: a new runner image
   recompiles everything, cold (DuckDB's step about 26 to 31 minutes,
   measured under CMake, the Windows log's §4.3).
4. **The MSVC toolchain is ours, rule-based, with no flag of its own** (spec
   §6.2). `@sq_msvc` runs `vcvarsall.bat <amd64|arm64>` (the machine's
   processor, never a cross build) once, from a minimal environment
   (`SystemRoot`, `ProgramData`, `ProgramFiles`, `ProgramFiles(x86)`, `TEMP` and
   the system's own `PATH` folders alone, so the runner's tool cache, Git's
   folders and the job's variables cannot reach it), and gives the toolchain
   `cl.exe`, `link.exe` and `lib.exe` by path, and as the environment of every
   action `INCLUDE`, `LIB`, `LIBPATH` and only the `PATH` entries
   `vcvarsall.bat` added: nothing of the runner's own `PATH`, so an action's key
   does not hold a folder that differs between two runs (a check that a warm run
   executes no action holds it, task 3). The toolchain writes MSVC's spelling of
   Bazel's own arguments (`/nologo`, `/c`, `/Fo`, `/I`, `/external:I` with
   `/external:W0` for third-party and system folders, `/D`, `/showIncludes` with
   the feature `parse_showincludes`, `/OUT:`, `/WHOLEARCHIVE:`, the archiver's
   `/OUT:`), with Windows' artifact names (`.obj`, `.lib`, `.exe`, `.dll`) and
   the feature `targets_windows`, and with rules_cc's legacy features of GCC's
   syntax (`-o`, `-c`, `-I`, `-MD`, `-Wl,`) turned off, each overridden by one
   of ours or listed as not offered (`no_legacy_features`), read from rules_cc
   0.2.29's own `cc/private/toolchain/windows_cc_toolchain_config.bzl` and
   nothing else of it: not its `/bigobj`, `/EHsc`, `/Zm500`, `/D_WIN32_WINNT`,
   `/DNOMINMAX` or `/std:c++17`, which would be flags of the toolchain's. The
   repeatable-build settings (spec §6.2's (c)) on MSVC are `/Brepro` on the
   compile, the archive and the link, and nothing else: MSVC has no documented
   prefix map, and the execution root's path is fixed by the output root (ruling
   5), so the objects' recorded paths do not move between runs; a relink of the
   same objects giving the same bytes is held by a test (task 3), as part 1 held
   it on macOS. Not rules_cc's detected toolchain (its flags), not clang-cl (the
   Windows spec §4.1: MSVC, clang-cl only as the written fallback, which would
   be his call). Rests on: spec §6.2; part 1's toolchains. Costs: about 150
   lines of `cc_args` for MSVC's syntax, which no rule set maintains for us;
   task 3 stops the part if rules_cc's rule-based rules cannot carry `cl`
   (ruling 4's condition, task 3's step 5).
5. **A short output root on the runner, symlinks and runfiles on.** On the
   Windows runner `bazel.yml` writes the runner's home `.bazelrc` from
   `engine/bazel/windows_runner.bazelrc` (`startup --output_user_root=C:/sqb`
   and `startup --windows_enable_symlinks`): startup options cannot be
   chosen by system in the workspace's `.bazelrc`, the home file is read
   after it, and the inventory's §8.10 says to use a short root for MSVC's
   path limits (a 260-character path is the limit `cl.exe` and `link.exe`
   still meet; the default root under `C:\Users\runneradmin\.cache\...` and a
   32-character hash eats about 75 of them before `bazel-out`). The
   workspace's `.bazelrc` gains `build:windows --enable_runfiles`, so every
   test reads a runfiles tree as on macOS and Linux (the runner's user is an
   administrator and may make symbolic links). The disk cache, the
   repository cache and DuckDB's ccache keep their `~/.cache/sqlearn/` paths,
   which the Actions cache saves. Costs: a store on the runner only, its row
   on the stores page; a developer's Windows machine (none today) would need
   the same home file, which the stores page says.
6. **Bash is Git for Windows' bash**, `C:\Program Files\Git\bin\bash.exe`,
   named to Bazel by `BAZEL_SH` in `bazel.yml`'s Windows job, and checked
   (task 2's probe) to be Git's, not WSL's. Every test program keeps running
   through `engine/bazel/sanitizer_env.sh` (the index plan, "Part 8, from part
   5a": "Windows needs bash for the launcher, or a twin of it"): bash, one
   launcher on every place, no twin. On `windows-11-arm` that bash is an
   emulated x64 program, which starts the native arm64 programs; #89's stage
   1 accepted the same (the Windows log's §3.2, "to confirm" there).
7. **No sandbox on Windows**: Bazel's Windows sandbox is not taken, actions
   and tests run locally (its default there). A test reading an undeclared
   file is caught on macOS and Linux, whose sandboxes are on;
   `//engine/bazel/tests:sandbox_test` is incompatible on Windows, listed.
8. **The flavours MSVC builds are dev, debug, release and profile**, each
   from `engine/cmake/hardening.cmake`'s `sq_msvc_flavor` and
   `warnings.cmake`'s MSVC lines, line by line (task 4). Any other flavour on
   Windows fails every C++ target through the flavour guard with "needs
   Clang; MSVC builds dev, debug, release and profile" and its `Fix:` line,
   as CMake fails it. `dev` carries AddressSanitizer on both processors with
   no probe (CMake probes, `SQ_MSVC_HAS_ASAN`; #89's stage 1 showed it links
   on x64 and arm64): the `asan` canary fails the run if a runner's MSVC
   ever stops linking it, which is then brought to Tomas, not silently
   built without it. The C runtime is static everywhere (`/MT`, `/MTd` in
   debug and dev), as the module needs (the Windows log's §4.2).
9. **No check runs on Windows.** Today's Windows stages run none (the tooling's
   tests are skipped, clang-tidy reads no Windows source: the Windows log's §4.4
   and §4.8), and #89's pause holds for everything beyond the two stages (spec
   §8). Every test tagged `check` is incompatible on Windows through one
   constant, `SQ_NOT_ON_WINDOWS` in `platforms.bzl`, and Windows' by-change run
   filters them out by tag (`--test_tag_filters=-full,-check`), so the skip
   list does not carry about 560 of them; a test
   (`//engine/bazel/tests:windows_checks_test`) holds that every check macro
   takes its compatibility from that one function, so the filter hides none that
   would run there. **This departs from the index plan's "Part 8, from part
   6"**, which asks that the five Windows sources the cover test names "get
   their tidy units there": every check's test is incompatible on Windows by
   that constant, and **the five Windows sources' clang-tidy units are not
   built**. Not because no clang-tidy is there: Visual Studio's image may
   ship one with its Clang component, and ruling 3's logic (the image's
   tools, their versions in the identity) would accept it; it was not tried,
   and whether to try it, or another, is left to Tomas. The cover test keeps
   naming them, its reason changed to say so. Costs: a Windows-only line can
   still slip past clang-tidy, as today (the Windows log's §4.8 asks him the
   same). Task 11's step 4 and "Waiting on Tomas" say it is a departure.
10. **What is not built on Windows under Bazel, as under CMake today**: the
    SQL tests (no Windows stage runs them), the wheel and its checks (stage
    3), BLAS, LAPACK, the gram and linalg groups, their extension functions
    and their validation runners (`SQ_BLAS` is off on Windows), `leaks`, the
    Clang-only flavours, fuzzing, mutation, coverage, the benchmark programs,
    the docs, the licence check, the sandbox test, and Python 3.13 and 3.14
    (Windows' tests run on 3.12 alone, as `just/test.just` says today). Each
    is incompatible through `target_compatible_with`, and each test among
    them is a line of `engine/bazel/skipped_on_windows.txt` with its reason,
    by part 5a's scheme (sections `[change]`, then one a row of `full.sh
    --place windows`), read by the same skip check `bazel.yml` runs on
    Linux.
11. **`sq_by_place` takes Windows optionally.** `sq_by_place(what,
    macos_arm64, linux_x86_64, linux_aarch64, windows_x86_64 = None,
    windows_aarch64 = None)`, and the same keywords on `sq_by_compiler` and
    `sq_with_the_step`: a select whose caller gives no Windows value keeps
    no Windows branch and fails there with its message, now ending "Windows
    builds the two stages of part 8 alone; the rest waits for #89". So each
    select is decided for Windows by the task that needs it, and an
    undecided one fails loudly on the first Windows analysis, never with a
    guessed value. `SQ_PLATFORMS` gains the two Windows settings only where
    every value is given (task 1 says which).
12. **The full tier on Windows is three rows**, `dev`, `debug` and `release`
    (`full.sh --place windows`), each over Windows' own C++ patterns
    `CXX_WINDOWS` (ruling 19) and, in `dev` and `release` from task 10 on,
    the module and the Python tests (8b); every Windows row, `dev` among
    them, filters `-check` (unlike macOS's and Linux's `dev` rows, which run
    every check), and `full_rows_test` holds that. `profile` is built in no
    row (no Windows stage built it), and `NO_ROW`'s line for `debug` says
    "no proof runs it on macOS or Linux" now that Windows has a `debug` row.
    The table's load column reads `uptime`, which Git's bash has not: on
    Windows the column says `n/a`. This settles "Part 8, from part 5b".
13. **Bazel's Windows entries in the Actions cache follow part 4's scheme**
    (`bazel-windows-x64-<run>-<attempt>`, the newest of the place on this
    ref else `main`'s, pruned after a whole run that passed, cleaned by
    `clean.yml`). Two things today keep a Windows entry from that scheme,
    and task 2 fixes both: `validation/_github_caches.py`'s `BAZEL` pattern
    names the Linux places alone, so `clean.yml` would never clean a Windows
    entry; and `bazel.yml`'s prune runs only with `wheel` on, which Windows
    has not (ruling 20), so its condition becomes the place's: a whole run
    that passed on the default patterns, and the wheel only where the place
    builds one. The repository's usage was 6.38 GB on 2026-12-06 against
    `clean.yml`'s 8 GB bound, and a Windows entry may be 1 to 1.5 GB: before
    the first Windows save (task 2) and after each, the usage is read. If the
    next save would pass 7 GB, the merged branches' entries
    (`bazel-part-4`'s and `bazel-part-5`'s, about 3 GB, on refs merged into
    `main`) are deleted first (`gh cache delete`, each key named in the
    task's report), on his pre-authorisation of GitHub actions for this
    part, listed under "Waiting on Tomas"; past 8 GB after that, the part
    stops and asks him which entries go. DuckDB's Release objects carry no
    debug information on Windows (the 2 GB lesson of the Windows log's
    §4.7).
14. **`MODULE.bazel.lock` gains Windows' facts by `bazel.yml`'s `lock`
    input**, as part 4 did for Linux: the run updates the lock on each
    Windows place and uploads it; the agent commits it after reading the
    diff, which must add Windows' facts alone (rules_python's interpreters and
    the hub's wheels for `windows_x86_64` and `windows_aarch64`).
15. **The layering check stays Clang's.** Bazel's `layering_check` is Clang's
    module maps, which `cl` has not: the MSVC toolchain does not offer the
    feature, so a package asking for it gets nothing on Windows, and macOS
    and Linux keep holding the layering (and `//engine:layering_test`, a
    check, runs there alone, ruling 9). `parse_headers` is offered, as a
    compile of the header alone, `/TP /c <header>`, into the `.processed`
    file Bazel declares for it (changed in task 3: `/Zs /TP`, as planned,
    writes no output, and Bazel fails the action that wants it, runs
    47631340636 and 47631343361; no wrapper on Windows could write the empty
    file the Clang toolchains' wrapper writes). Costs: an include of a group
    not depended on, written in a Windows-only file, is caught nowhere; there
    are five such files; a header's parse on MSVC also generates its code, a
    little more time than a syntax check.
16. **DuckDB's step on Windows** (8b, task 8) runs today's CMake answers of the
    Windows log's §4: Ninja (never Visual Studio's generator, which ignores
    ccache), the static C runtime (`MultiThreaded`), DuckDB's Release with no
    debug information, ccache with `CCACHE_COMPILERCHECK=content` (`cl` takes no
    `--version`),
    `_SILENCE_CXX20_OLD_SHARED_PTR_ATOMIC_SUPPORT_DEPRECATION_WARNING` on the
    bindings alone (DuckDB's headers, MSVC's deprecation), no flag of ours on
    DuckDB's own sources. It builds no `unittest` there (no SQL test runs on
    Windows, ruling 10). `step_flags_test` holds its lines on Windows too;
    `step_paths_test` is not Windows' (its allowed folders are the lock's and
    Xcode's; Windows' are the image's Visual Studio and Windows SDK, unlocked,
    ruling 3), listed: its subject, the licence check, is stage 3's.
17. **The module on Windows is `_duckdb.pyd`**, a DLL of the stable ABI
    (`python3.lib` of Bazel's Python 3.12), linked with `/MAP`; the map is
    made and kept as the run's artifact, and read by nothing yet:
    `module_map_test` and `module_shape_test` are not Windows' (MSVC's map
    is read by `just crash-report`, stage 3), listed.
18. **The Python tests on Windows are today's scope**: the files of
    `tests/conftest.py`'s `WINDOWS_SKIPPED` (the Mac's and Linux's tooling)
    are incompatible there, through one list in `engine/bazel/pytest.bzl`
    held equal to that tuple by a test, so the stage's scope cannot drift
    from today's while both exist. A second list beside it,
    `SQ_WINDOWS_NOT_BUILT`, holds the Python test files whose subject ruling
    10 does not build on Windows (the SQL tests', the wheel's, the gram and
    linalg runners'), each with its reason, so the first list stays exactly
    `conftest.py`'s. Every other test file runs, its skips on Windows declared
    under `skips_on["windows"]` with their reasons, as Linux's and macOS's
    are; today's tree skips some on `win32` inside files that run
    (`tests/engine/test_gram_memory.py`, `test_linalg_memory.py`, the three
    "POSIX signals" cases of `test_crash_report.py`, `test_build.py`'s), and
    each is such a line (task 10). *Amended in task 10*: `SQ_WINDOWS_NOT_BUILT`
    holds the files whose subject is not built **or not exercised** on
    Windows: `test_crash_report.py`, `test_gram_memory.py` and
    `test_linalg_memory.py` are there, not under `skips_on`, since every test
    of each skips on `win32` today (the crash report's three are POSIX
    signals', its subject built).
19. **Stage 1 has a Windows pattern set of its own.** Before 8b no Python
    exists on Windows under Bazel, and `//engine/...` holds
    `//engine/bazel/python/...`, the module, the extension, the wheel and
    the Python-run tests of `//engine/bazel/...` (the cases files of
    `check_main`, `compile_lines`, `full_rows_test` ...), which cannot be
    analysed there yet. So `full.sh` names `CXX_WINDOWS`: `CXX` less
    `//engine/bazel/python/...` and every `py_test` package of
    `//engine/bazel/...` (written out, one exclusion a package, in
    `full.sh`), and `bazel.yml`'s default patterns on Windows are
    `CXX_WINDOWS` until task 10 widens them to `//...`; the skip check runs
    on that named set (it runs on the default patterns alone, and on Windows
    those are the set). Every probe of 8a is a shell test: the hello
    program's machine type (task 3's `machine_test`) is an `sh_test` that
    reads the PE header with `od`, not a Python test. Costs: two pattern
    sets to keep in step until task 10; `full_rows_test` holds the second.
20. **`wheel` is ignored on Windows.** `bazel.yml`'s `wheel` input defaults
    to `true`; no Windows wheel is built (stage 3), so on Windows the run
    treats it as `false` and says so in its log ("the wheel is not built on
    Windows: stage 3 of #89"), rather than refusing a run started with the
    defaults.

## Not in this part

- **Stages 3 and 4 of #89**: the Windows wheels, `just crash-report` reading a
  Windows report with MSVC's map, Windows in `all`: paused (spec §8, "#89's
  pause holds for everything beyond those two stages").
- **The checks on Windows** (ruling 9), and clang-tidy for the five Windows
  sources: his call on a Windows clang-tidy.
- **The old Windows path** (`run.yml` with `place=windows-*`, the `prepare`
  action's Windows steps, `just runner msvc`, `just/tools.just`'s Windows
  recipe, `engine/cmake/`'s MSVC lines): untouched, deleted or moved at part 7.
  `bazel.yml` calls `just runner tools` and `just runner msvc` through the
  `prepare` action as they are.
- **`tests/conftest.py`'s `WINDOWS_SKIPPED`**: kept for the old commands;
  Bazel's Windows list is held equal to it by a test (8b, task 10).
- **The cut-over's items** (part 7): untouched.

Pieces built early by an earlier part whose subject is part 8's, reviewed in
task 1 under Tomas's rule of 2026-12-04 (kept unless the review finds a flaw):
none is listed (the index plan: "Built early by part 4 ... none", "by part 5a
... none", "by part 6 ... none"; part 5's `full.sh` is part 7's). Task 1 reads
the Windows-facing pieces that parts 1 to 6 did build: `sq_not_built`'s
constant, `identity.bzl`'s and `fetch.sh`'s refusals, `step.sh`'s system
case, the cover test's five named sources, `bazel.yml`'s place check.

## What this part asks of the machine and the network

- **This Mac**: every task's Mac checks (the by-change tier of `//...`, warm,
  several times a task); no Windows build. No benchmark.
- **The network, from this Mac**: nothing new (Bazel's Windows binaries are
  checked by their SHA-256 on the runner, fetched there).
- **GitHub**: about 20 to 30 dispatches of `bazel.yml`, each of both Windows
  places (8a about 12 to 18, 8b about 8 to 12), plus about 6 Linux
  dispatches for the commits that touch shared files; about 15 pushes of the
  branch, each starting `checks.yml`. A cold Windows run with DuckDB's step
  is expected at 40 to 60 minutes (CMake's took 31 to 41, the Windows log's
  §4.3); the engine alone about 10. Roughly 30 to 50 runner-hours, free (a
  public repository). The cache's usage watched against 8 GB (ruling 13).

## Review focus

1. **The wrong processor**: Git's bash says `x86_64` on the arm64 runner.
   `fetch.sh` picking the x64 Bazel there, or `vcvarsall.bat` run for `amd64`
   on arm64, compiles x64 objects that run emulated and pass. Task 2's
   case with a faked registry, and task 3's probe: the hello program's
   machine type read from its PE header (`0xAA64` on arm64, `0x8664` on x64)
   against the registry's.
2. **A flag that is the toolchain's, not ours**: rules_cc's MSVC defaults
   (`/EHsc`, `/bigobj`, `/D_WIN32_WINNT`, `/std:c++17`, `/MD`) leaking in
   through a legacy feature turned on by default. The probe's allow-list
   test (`args_test`) on Windows, and each group's `args_test`, which already
   hold every line to `flags.bzl`'s.
3. **A test that passes having run nothing**: a launcher under bash that
   exits 0 when the program is not found, a Catch2 filter (`~[dies]`) that
   matches every case, a must-not-compile case that fails for a missing
   header and not for its warning (its control must build), a leak canary
   that passes where it must fail (the Windows log's §4.2). The twins' list
   (task 6) and each canary's expected report.
4. **The stores out of the cache's reach**: `~` read by a native Bazel under
   Git's bash, `HOME` given as `/c/Users/...`, so the disk cache or DuckDB's
   ccache lands where `actions/cache` saves nothing and every run is cold
   while green. Task 2's probe prints `bazel info` and each store's real
   path and fails when one is not under the folders `bazel.yml` saves.
5. **Line ends and paths**: a CRLF checkout (`.gitattributes` says `eol=lf`;
   the probe reads one shell script's bytes), a backslash path in a
   generated file a POSIX tool reads, a path past 260 characters in DuckDB's
   step (8b) or a deep `_virtual_includes` folder. Task 2's probe and task
   8's longest path, measured.

## The files

| Path | What it is |
|---|---|
| `engine/bazel/platforms.bzl`, `engine/bazel/platforms/BUILD.bazel` | the Windows settings, the selects' Windows keywords, `SQ_NOT_ON_WINDOWS`, the message (task 1) |
| `tools/fetch.sh`, `tools/checksums.txt` | Bazel on Windows (task 2) |
| `engine/bazel/windows_runner.bazelrc`, `.bazelrc` | the runner's startup lines; `build:windows` (task 2) |
| `.github/workflows/bazel.yml` | the Windows places and steps, `wheel` ignored there, the prune's condition by place (task 2); the `flavor` input and the `today` job's Windows form (task 4); the skip check's list by system (task 5); `today`'s engine tests (task 6) and Python tests (8b) |
| `validation/_github_caches.py`, `tests/validation/test__github_caches.py` | `clean.yml` cleans Windows' Bazel entries (task 2) |
| `engine/bazel/toolchain/probe/windows/` | the Windows probe: the shell, the stores, the paths (task 2); the program's machine type (task 3) |
| `engine/bazel/toolchain/msvc.bzl`, `engine/bazel/toolchain/repos.bzl` | `@sq_msvc`; the one helper of the tools' loop (tasks 1 and 3) |
| `engine/bazel/toolchain/identity.bzl` | the tools' identity on Windows (task 3) |
| `engine/bazel/toolchain/BUILD.bazel`, `MODULE.bazel` | the MSVC toolchains and their registration (task 3) |
| `engine/bazel/toolchain/probe/allowed.bzl`, `args_test.bzl` | MSVC's allow-lists (task 3) |
| `engine/bazel/flags.bzl`, `engine/bazel/flags_test.bzl` | MSVC's flags a flavour, and their tests (task 4) |
| `engine/bazel/third_party/{catch2,rapidcheck,cpptrace}.BUILD` | their Windows branches (task 4) |
| `engine/bazel/group.bzl`, `engine/bazel/compile_test.bzl` | test arguments by place, the leak check in debug, the canaries and the must-not-compile case on MSVC (tasks 4 and 5) |
| `engine/src/{raw,crash,gram,linalg}/BUILD.bazel`, `engine/bazel/blas/BUILD.bazel`, `engine/tests/msvc/BUILD.bazel` (new) | the Windows sources and what is not built there (task 5) |
| `engine/bazel/skipped_on_windows.txt` (new) | the Windows skip list (tasks 5, 6, 8b) |
| `engine/bazel/full.sh`, `engine/bazel/tests/full_rows_test.py` | `CXX_WINDOWS` and `--patterns` (task 2); Windows' rows (task 6) |
| `BUILD.bazel` | the cover test's reason for the five Windows sources (task 5) |
| `MODULE.bazel.lock`, `engine/bazel/python/` | Windows' facts; the hub and the interpreter there (8b, task 7) |
| `engine/bazel/duckdb/`, `engine/bazel/toolchain/repos.bzl` (`@sq_build_tools`) | DuckDB's step under MSVC (8b, task 8) |
| `engine/bazel/module.bzl`, `engine/module/`, `engine/extension/`, `engine/src/bindings/` | the module `_duckdb.pyd` (8b, task 9) |
| `engine/bazel/pytest.bzl`, the `BUILD.bazel` files of `tests/` | the Python tests on Windows (8b, task 10) |
| `docs/adr/0084-the-tools-are-locked-by-pixi.md` | Windows' line (task 2) |
| `docs/architecture/stores.md`, `docs/architecture/testing.md`, `docs/architecture/setup.md` | the new stores; how Windows is run under Bazel (tasks 2, 6) |
| `docs/plans/2026-12-03-bazel.md` | "Part 8a, as built", the run table, "Measured" (task 6) |

---

### Task 1: Windows as a place of the build, on the Mac

What parts 1 to 6 left Windows-facing is read; the places' home learns
Windows without building anything there yet; the toolchains' tool loop gets
its one helper before MSVC makes a third (spec §9, part 8's item).

**Files:**

- Modify: `engine/bazel/platforms.bzl`, `engine/bazel/platforms/BUILD.bazel`
  (`windows_x86_64`, `windows_aarch64`; the `platform()` targets of both, for
  the analysis tests below), `engine/bazel/toolchain/repos.bzl` (the helper),
  `engine/bazel/tests/one_home_test.py`, `engine/bazel/tests/BUILD.bazel`
- Create: `engine/bazel/tests/places_test.bzl` (analysis tests of the selects
  under the Windows platforms, with rules_testing, already a dependency)
- Test: `//engine/bazel/tests:places_test`,
  `//engine/bazel/tests:one_home_test`,
  `//engine/bazel/toolchain/tests:toolchain_failures_test`

**Interfaces:**

- Produces: `sq_by_place(what, macos_arm64, linux_x86_64, linux_aarch64,
  windows_x86_64 = None, windows_aarch64 = None)`; `sq_by_compiler(what,
  apple, llvm, msvc = None)` (`msvc` the value on both Windows places);
  `sq_with_the_step(what, on_windows = False)` (`True`: compatible on both
  Windows places); `SQ_WINDOWS = ["//engine/bazel/platforms:windows_x86_64",
  "//engine/bazel/platforms:windows_aarch64"]`; `SQ_NOT_ON_WINDOWS`, a
  `target_compatible_with` value incompatible on both Windows settings and
  `[]` elsewhere; `sq_check_compatibility(given = [])`, `given` plus
  `SQ_NOT_ON_WINDOWS` (a select of both), which task 5's check macros call;
  `sq_not_built`'s Windows sentence as ruling 11 words it.
  In `repos.bzl`: `_tools(rctx, tools, dsymutil = "")`, which writes one
  wrapper a tool from a `{name: absolute path}` dict and is the one loop the
  Apple, locked-LLVM and (task 3) MSVC rules call.

- [x] **Step 1: Read what parts 1 to 6 built for Windows.** The index plan
  lists no piece built early for part 8. Read the Windows-facing ones
  (`_ELSEWHERE`, `identity.bzl`'s and `fetch.sh`'s refusals, `step.sh`'s
  `case`, the cover test's five sources, `bazel.yml`'s place check,
  `sq_pytest`'s `skips_on` systems, `skipped_on_linux.txt`'s scheme) and
  write in the task's report which each later task changes; a flaw found is
  fixed in the task that owns the file.
- [x] **Step 2: Write the failing tests.** In `places_test.bzl`, analysis
  tests under `--platforms=//engine/bazel/platforms:windows_x86_64` and
  `:windows_aarch64` (a transition on the test's target, as part 5a's
  `crash_out_of_tysan_test` does for flavours): a stand-in target whose
  attribute is `sq_by_place(..., windows_x86_64 = ["x"], windows_aarch64 =
  ["a"])` resolves to `["x"]` and `["a"]`; one whose caller gives no Windows
  value fails analysis with a message containing "Windows builds the two
  stages of part 8 alone" and "Fix:"; a target with
  `target_compatible_with = SQ_NOT_ON_WINDOWS` is incompatible under both
  and compatible under `macos_arm64`. In `one_home_test.py`: the two Windows
  settings are defined once, in `//engine/bazel/platforms`. In
  `toolchain_failures_test.py`: each repository rule's failure on an
  unknown system still ends with a `Fix:` line (its cases unchanged, the
  message read from the new constant).
- [x] **Step 3: Run them** → `tools/bin/bazel test
  //engine/bazel/tests:places_test //engine/bazel/tests:one_home_test`
  fails (the settings and keywords do not exist).
- [x] **Step 4: Write** the settings, the keywords, `SQ_WINDOWS`,
  `SQ_NOT_ON_WINDOWS`, the message; and the helper `_tools` in `repos.bzl`,
  with `_apple_clang_impl` and `_locked_llvm_impl` calling it (no wrapper's
  bytes change: the wrappers' digests in the tools' identity are read
  before and after, and equal). `SQ_PLATFORMS` and `sq_on_our_platforms`
  keep the three places until task 7 gives the hub its Windows branches.
- [x] **Step 5: Run** the three tests → pass; `tools/bin/bazel test
  --test_tag_filters=-full //...` → as many pass as before, plus the new;
  no target recompiled (`--build_event_json_file`, no `CppCompile`
  executed: the helper changed no wrapper).
- [x] **Step 6: Commit**: `build: Windows as a place of Bazel's build
  (#106)`.

### Task 2: Bazel on GitHub's Windows runners

Bazel is fetched and starts on both Windows runners, with the shell, the
runfiles, the output root and the stores the later tasks need, proved by a
probe that compiles nothing.

**Files:**

- Modify: `tools/fetch.sh` (a `MINGW*|MSYS*` branch: the processor from the
  registry's `PROCESSOR_ARCHITECTURE`, read by `reg query` under
  `Session Manager\Environment` as `just runner check` reads it, `AMD64` →
  `windows-x86_64`, `ARM64` → `windows-arm64`; the release's name carries `.exe`
  on Windows alone (`bazel-9.3.3-windows-arm64.exe`, where the other places'
  have no suffix), so the URL, the checksum's line and the installed name take
  the suffix from one variable; Bazel's binary to `.pixi-bin/bazel.exe`,
  checked, and copied to `bin/bazel.exe`; pixi, gitleaks and buildifier skipped
  on Windows with one line saying why), `tools/checksums.txt` (the two binaries'
  lines, from the release's `.sha256` files, read and set beside a local
  `shasum -a 256` of each download on this Mac), `.bazelrc`
  (`build:windows --enable_runfiles`; a comment naming
  `engine/bazel/windows_runner.bazelrc`), `.github/workflows/bazel.yml` (the
  places `windows-x64` → `windows-2025` and `windows-arm64` → `windows-11-arm`
  in both maps and the place check; on Windows: `BAZEL_SH`, the home `.bazelrc`
  copied from the repository's file, `bash tools/fetch.sh`; the Linux-only steps
  (`sysctl`, the `/tmp` listing, auditwheel and the manylinux image) under
  `if: runner.os == 'Linux'`; the `today` job's place check likewise; on Windows
  `wheel` treated as `false`, said in the log (ruling 20); the prune's condition
  made the place's: the default patterns and a passed run, and the wheel only
  where the place builds one (ruling 13); Windows' default patterns
  `CXX_WINDOWS`, ruling 19, read from `full.sh --patterns windows-change`, a new
  flag printing them), `engine/bazel/full.sh` (`CXX_WINDOWS` and
  `--patterns <set>`; no Windows row yet, task 6),
  `engine/bazel/tests/full_rows_test.py` (`CXX_WINDOWS` is `CXX` less the
  packages ruling 19 names, no more), `validation/_github_caches.py` (`BAZEL`
  takes `windows-(?:arm64|x64)` beside Linux's places, so `clean.yml` cleans
  Windows' entries by Bazel's rule) and its test
  `tests/validation/test__github_caches.py` (a Windows key kept as the newest of
  its place and ref, an older one deleted, a key of an unknown place still
  refused), `docs/adr/0084-the-tools-are-locked-by-pixi.md` (Windows' line:
  Bazel's pinned release binary alone, the rest the image's and
  `just runner tools`' as today), `docs/architecture/stores.md` (the output root
  `C:/sqb` on the Windows runner; Bazel's Windows entries in the Actions cache
  row), `tests/checks/test_tools_fetch.py` and `tests/checks/test_workflows.py`
  (new cases beside the old)
- Create: `engine/bazel/windows_runner.bazelrc`,
  `engine/bazel/toolchain/probe/windows/BUILD.bazel` and
  `engine/bazel/toolchain/probe/windows/shell_test.sh` (`sh_test`
  `//engine/bazel/toolchain/probe/windows:shell_test`, compatible on
  Windows alone)
- Test: `//tests/checks:test_tools_fetch`, `//tests/checks:test_workflows`,
  the probe on the runners

**Interfaces:**

- Produces: `bash tools/fetch.sh` on a Windows runner leaves
  `tools/bin/bazel.exe` (the runner's processor's); `bazel.yml -f
  place=windows-x64|windows-arm64` (inputs as today; `wheel` ignored on
  Windows, ruling 20); `BAZEL` in `_github_caches.py` matching
  `bazel-windows-x64-<run>-<attempt>`; the probe's checks, which later tasks
  extend.

- [x] **Step 1: Write the failing tests.** In `test_tools_fetch.py`: with a
  fake `uname` printing `MINGW64_NT-10.0-26100` and `x86_64`, and a fake
  `reg` printing `PROCESSOR_ARCHITECTURE    REG_SZ    ARM64`,
  `fetch.sh` chooses `bazel-9.3.3-windows-arm64.exe` (read from the URL it
  asks a fake `curl` for); with `AMD64`, the x86-64 one; with `x86`, it
  refuses with "No tools are locked" and `Fix:`; on Windows it asks for no
  pixi archive. In `test_workflows.py`: `bazel.yml`'s two `runs-on` maps
  name the Windows places with `validation/_places.py`'s runners (the
  existing equality case, extended), every step that runs `sysctl`,
  `find -printf` or `_manylinux` is under `runner.os == 'Linux'`, and the
  prune's condition does not read `inputs.wheel` alone. In
  `test__github_caches.py`: two `bazel-windows-arm64-` keys on one ref, the
  older deleted and the newer kept; today `BAZEL` does not match them, so
  the case fails.
- [x] **Step 2: Run** `tools/bin/bazel test //tests/checks:test_tools_fetch
  //tests/checks:test_workflows //tests/validation:test__github_caches` → the
  new cases fail.
- [x] **Step 3: Write** `fetch.sh`'s branch, the checksums, the `.bazelrc`
  line, the runner file, `bazel.yml`'s Windows steps. The probe
  `shell_test.sh` checks, each failing with its `Fix:` line: `BASH_VERSION`
  is set and `$BASH` is under `Git` (not `System32`, WSL's); its own runfiles
  are a tree of links (`--enable_runfiles`); `bazel info output_base`
  (passed in by the workflow as `SQ_OUTPUT_BASE`) begins `C:/sqb`; the disk
  cache, the repository cache and `~/.cache/sqlearn/duckdb-ccache` resolve
  under `$USERPROFILE/.cache/sqlearn` (Review focus 4); this script's bytes
  hold no `\r` (Review focus 5); and the longest path under the output base
  so far, printed. The workflow's own steps after the tests run on Windows
  as on Linux and are part of the probe: `just runner bazel list`,
  `tested`, `skipped`, `prune` and `changed` (`validation/_bazel_runs.py`,
  under `uv run` on Windows) each run in this round and their output is read
  in the log; one that fails on Windows paths or line ends is fixed here,
  with a case in `tests/validation/test__bazel_runs.py`.
- [x] **Step 4: Run** the two Mac tests → pass; `tools/bin/bazel test
  --test_tag_filters=-full //...` on the Mac → passes (the `.bazelrc` line
  is Windows' alone).
- [x] **Step 5: Commit**: `ci: Bazel on GitHub's Windows runners (#106)`.
- [x] **Step 6 [GitHub]**: push; read the cache's usage (`gh api
  repos/glaucis/sqlearn/actions/cache/usage`); if a Windows save could take
  it past 7 GB, delete the merged branches' entries first (ruling 13, each
  key in the report); past 8 GB after that, stop;
  dispatch `bazel.yml -f place=windows-x64 -f wheel=false -f
  patterns=//engine/bazel/toolchain/probe/windows:all` and the same for
  `windows-arm64`. Expected: `fetch.sh` names the place's binary, Bazel
  starts, the probe passes and prints its paths. A failure is read in full
  before the next round. Write the run ids, minutes and the longest path.
- [x] **Step 7 [GitHub]**: the analysis round, as every later round begins:
  `bazel build --nobuild --keep_going --config=ci //...` on both places
  (a `bazel.yml` step before the tests' build, on Windows alone, `if:
  runner.os == 'Windows'`, its log kept). Expected now: it fails, naming
  every package that has no Windows answer yet (the toolchain first). Save
  the list in the task's report: it is tasks 3 to 9's work list, each line
  ticked by the task that clears it.
- [x] **Step 8 [GitHub]**: both Linux places by change on the branch →
  green, as part 6's last runs on `bazel-part-6` (47614712512,
  47614714787, its tree merged into `main` unchanged), the skip check exact.
  Commit any fix with its own message.

### Task 3: The MSVC toolchain

**Files:**

- Create: `engine/bazel/toolchain/msvc.bzl` (the macro that writes the
  toolchain's `cc_args`, `cc_tool`s and `cc_toolchain` from `@sq_msvc`'s
  values, as `apple.bzl` and `llvm.bzl` do),
  `engine/bazel/toolchain/probe/windows/machine_test.sh` (an `sh_test`,
  ruling 19: the hello program's PE machine type, read with `od` at the
  offset the `e_lfanew` field at `0x3C` gives, plus 4, against the
  registry's processor), `engine/bazel/toolchain/probe/windows/relink_test.sh`
  (new, written from scratch: no macOS test of the kind exists to copy)
- Modify: `engine/bazel/toolchain/repos.bzl` (`sq_msvc`, the repository
  rule: `vswhere -latest -products * -requires
  Microsoft.VisualStudio.Component.VC.Tools.<x86.x64|ARM64>
  -property installationPath`, then `cmd /c "<vcvarsall.bat> <amd64|arm64>
  >nul && set"` run with ruling 4's minimal environment, its `set` read
  against that environment's so only `INCLUDE`, `LIB`, `LIBPATH` and the
  `PATH` folders it added are kept; the processor from `rctx.os.arch`,
  refusing a Bazel whose processor is not the machine's; on another
  system it writes the labels the toolchain names, failing at use with a `Fix:` line, as
  `@sq_apple_clang` does on Linux), `engine/bazel/toolchain/identity.bzl`
  (Windows' material, ruling 3), `engine/bazel/toolchain/BUILD.bazel`
  (`msvc_on_windows_x86_64`, `msvc_on_windows_aarch64`, each with the
  flavour guard), `MODULE.bazel` (`sq_msvc` and the two registrations),
  `engine/bazel/toolchain/probe/allowed.bzl` (MSVC's allow-list: ruling 4's
  arguments, by pattern), `engine/bazel/toolchain/probe/args_test.bzl`,
  `engine/bazel/toolchain/probe/BUILD.bazel` (the probe's tests compatible
  on Windows; `conda_config_test` and the Mach-O tests not, listed)
- Test: `//engine/bazel/toolchain/probe:args_test`, `:archive_args_test`,
  `:exec_args_test`, `:no_other_toolchain_test`,
  `//engine/bazel/toolchain/probe/windows:machine_test`, a relink test
  (below), on the runners; `toolchain_failures_test` on the Mac

**Interfaces:**

- Consumes: task 1's `_tools` helper, `sq_by_compiler(..., msvc = ...)`.
- Produces: `@sq_msvc//:cl`, `:link`, `:lib` (tools), `@sq_msvc//:defs.bzl`
  with `MSVC_ENV` (the dict of `INCLUDE`, `LIB`, `LIBPATH`, `PATH`),
  `MSVC_VERSION` (the banner's version), `ASAN_RUNTIME_DIR` (the folder of
  `clang_rt.asan_dynamic-<arch>.dll`, for task 4's test environment);
  toolchains `//engine/bazel/toolchain:msvc_on_windows_x86_64` and
  `_aarch64`.

- [x] **Step 1: Write the failing tests.** On the Mac, in
  `toolchain_failures_test.py`: `sq_msvc`'s `fail(` messages each end with a
  `Fix:` line naming Visual Studio's C++ tools for the processor. On
  Windows: `args_test` (part 1's, now compatible there) holds the compile,
  archive and link lines of `//engine/bazel/toolchain/probe:hello` to the
  MSVC allow-list and to nothing else; `no_other_toolchain_test` holds that
  no toolchain but ours resolves on Windows (`BAZEL_DO_NOT_DETECT_CPP_TOOLCHAIN`
  holds there too); `machine_test` reads `hello.exe`'s machine type
  (`0x8664` on x64, `0xAA64` on arm64) and the registry's processor, equal;
  `relink_test` links `hello` twice from the same objects into two files
  (two `cc_binary` targets over one `cc_library`, written for this task: no
  part wrote such a test for macOS) and holds their bytes equal
  (`/Brepro`).
- [x] **Step 2: Run** the Mac test → fails (no `sq_msvc`).
- [x] **Step 3: Write** `sq_msvc`, the macro, the identity's Windows branch,
  the registrations. The toolchain's `cc_args`: ruling 4's list, every one
  named for what it does, as `engine/bazel/toolchain/BUILD.bazel` names
  Apple's; the feature `parse_headers` (a header's parse is `/TP /c` of
  the header into its `.processed` file, a compile of it alone; changed in
  task 3 from `/Zs /TP`, MSVC's syntax check, which writes no output, ruling
  15); no `layering_check`, which is
  Clang's module maps and which MSVC has not (a package that asks for it
  gets nothing on MSVC; macOS and Linux keep holding the layering, and a
  case of `args_test` holds that no module-map argument reaches `cl`);
  `parse_showincludes` and `/showIncludes` for the inclusion check; the
  artifact name patterns `.obj`, `.lib`, `.exe` and `.dll`
  (`cc_toolchain`'s `artifact_name_patterns`, rules_cc's
  `cc/toolchains/artifacts`); the feature `targets_windows` on; every legacy
  feature of GCC's syntax (`-c`, `-o`, `-I`, `-MD`, `-MF`, `-Wl,`) off, by
  overriding it with ours or by `no_legacy_features`, so `args_test`'s
  allow-list is the whole line.
- [x] **Step 4: Run** the Mac tests → pass; the Mac's by-change tier →
  passes, unchanged.
- [x] **Step 5 [GitHub]**: both Windows places with the patterns
  `//engine/bazel/toolchain/probe/... ` → the probe's tests pass. **The
  stop condition of ruling 4**: if rules_cc 0.2.29's rule-based rules
  cannot give `cl` a working compile, archive and link (an action Bazel
  cannot run, `/showIncludes` not parsed so every header is an undeclared
  inclusion, a `cc_test` that does not link), after three tries, stop the
  part with what failed and the two ways on (rules_cc's
  `windows_cc_toolchain_config.bzl` with its defaults emptied, or
  clang-cl), both his call. Then the same dispatch again with nothing
  changed: its build events (`just runner bazel ran`) show no action
  executed and no test run (ruling 4's minimal environment: an action key
  holding a folder of the runner's `PATH` would rerun here).
- [x] **Step 6 [GitHub]**: Linux both places by change → green (the
  identity's and `repos.bzl`'s changes touched Linux's repositories).
- [x] **Step 7: Commit**: `build: a toolchain of ours for MSVC (#106)`.

### Task 4: MSVC's flags, the canaries and the third-party libraries

**Files:**

- Modify: `engine/bazel/flags.bzl` (each flavour's Windows branch, read line
  by line from `engine/cmake/warnings.cmake` lines 24 to 49 and 85 to 88,
  `engine/cmake/hardening.cmake` lines 81 to 147 and 317 to 330,
  `engine/cmake/groups.cmake` lines 20 to 28 and 209 to 218: the language
  (`/std:c++latest` or the exact C++23 switch this MSVC takes, `/permissive-`,
  `/utf-8`, `/Zc:__cplusplus`, `/EHsc`, `/Z7`), the warnings (`/W4`, the
  raised `/w4` list, `/WX`), `/fp:precise`, each flavour's levels and runtime
  (`/MT`, `/MTd`), the hardening define `_MSVC_STL_HARDENING=1`,
  `NOMINMAX` and `WIN32_LEAN_AND_MEAN`, `/guard:cf` and `/GS`, the link's
  `/DEBUG /OPT:REF /OPT:ICF /guard:cf` in release and profile; `dev`'s
  `/fsanitize=address` with its link's runtime, and its test environment
  (the ASan runtime's folder first on the test's `PATH`, from
  `ASAN_RUNTIME_DIR`); `SQ_THIRD_PARTY_COPTS`' MSVC form; the refusal of
  other flavours, ruling 8), `engine/bazel/flags_test.bzl` (the Windows
  rows), `engine/bazel/compile_test.bzl` (MSVC's must-not-compile list,
  `conversion` with control `/wd4244` alone, as
  `engine/tests/CMakeLists.txt` line 14 has it, `fallthrough`,
  `buffer` and `dangling` out with their reasons; the canaries by
  place: `asan` in `dev`, `msvc_leak` in `debug`, no `ubsan` or `lsan` on
  MSVC), `engine/bazel/tests/canaries_test.bzl` (Windows' expected sets),
  `engine/bazel/third_party/catch2.BUILD`, `rapidcheck.BUILD`,
  `cpptrace.BUILD` (cpptrace on Windows: symbols with dbghelp, unwinding with
  the Windows API, as `engine/cmake/cpptrace.cmake` lines 22 to 30; links
  `dbghelp`; the libdwarf guard kept), `engine/bazel/platforms.bzl` (the
  link constants' Windows values: no BLAS, no `-ldl`, `/WHOLEARCHIVE:*`
  allowed), `.github/workflows/bazel.yml` (an input `flavor`, `dev` by
  default, `debug`, `release` or `profile`, given to the by-change commands
  as `--config=<flavor>` on every place; refused with `tier=full`, whose rows
  name their own; the `today` job's Windows form, step 2),
  `tests/checks/test_workflows.py` (its cases)
- Create: `engine/tests/msvc/BUILD.bazel` (`:leak_check`, alwayslink, and
  the canary's sources; compatible on Windows alone)
- Test: `//engine/bazel:flags_test_*` (the analysis tests, under the Windows
  platform on the runners), `//engine/bazel/tests:canaries_test_<flavour>`,
  the must-not-compile tests, `//engine/bazel/tests:cpptrace_test`

**Interfaces:**

- Consumes: `@sq_msvc//:defs.bzl`'s `ASAN_RUNTIME_DIR`.
- Produces: `SQ_COPTS`, `SQ_RAW_COPTS`, `SQ_LINKOPTS`, `SQ_DEFINES`,
  `SQ_THIRD_PARTY_COPTS`, `SQ_TEST_ENVIRONMENT` with Windows values for
  `dev`, `debug`, `release` and `profile`; `SQ_TEST_PROGRAM_COPTS` (new: the
  extra options of a test program, `/wd4702` on MSVC, `[]` elsewhere);
  `//engine/tests/msvc:leak_check`.

- [x] **Step 1: Write the failing tests.** `flags_test.bzl` gains a row a
  flavour for Windows: the exact compile and link options of a group in
  `dev`, `debug`, `release` and `profile` under each Windows platform, copied
  from the CMake lines above (each option's line written beside it in a
  comment); a flavour of `SQ_NEEDS_LLVM` (`tsan`) under a Windows platform
  fails with "needs Clang; MSVC builds dev, debug, release and profile" and
  `Fix:`. `canaries_test_dev` on Windows expects `asan` alone,
  `canaries_test_debug` `msvc_leak` alone.
- [x] **Step 2 [GitHub]: Today's compile lines, read.** The rows are
  written from CMake's real lines, not from the CMake files alone, since
  CMake adds its own on MSVC: `CMAKE_CXX_FLAGS`' `/DWIN32 /D_WINDOWS /GR
  /EHsc`, the release's `/O2 /Ob2 /DNDEBUG`, the debug's `/Ob0 /Od /RTC1`
  (with `/RTC` taken out again in `dev`, `hardening.cmake`'s
  `sq_msvc_flavor`). `bazel.yml`'s `today` job learns Windows' first form
  here (its place check, `bash tools/fetch.sh`, the MSVC environment from
  the `prepare` action): it configures the presets `release`, `debug` and
  `dev` (`cmake --preset <p>` with Ninja and `cl`, no build) and uploads
  each `compile_commands.json` in `today-<place>`; task 6 makes it run the
  engine's tests. Dispatch both Windows places with `-f today=true -f
  patterns=//engine/bazel/toolchain/probe/...`, download the artifacts, and
  write one group's source's line a preset into the task's report. Then
  update step 1's rows to those lines, each option's source (CMake's
  default, or its file and line) in a comment.
- [ ] **Step 3: Run** the flags tests on the Mac → the macOS and Linux rows
  pass unchanged; **[GitHub]**: both Windows places with the patterns
  `//engine/bazel:all //engine/bazel/tests:canaries_test_dev` → the new
  rows fail (no Windows branch). Not run; see the index plan's "Part 8a, as
  built", its departures.
- [x] **Step 4: Write** the branches, the third-party files, the canaries,
  the must-not-compile list. Every MSVC option of ours comes from
  `flags.bzl` (Review focus 2). The leak check's canary expects
  "sqlearn: the debug heap found blocks never freed", as CMake's. `dev`'s
  link gets no AddressSanitizer option: CMake passes none at the link on
  MSVC (`hardening.cmake` lines 317 to 324), since objects compiled with
  `/fsanitize=address` name its libraries themselves and `link.exe` infers
  them; if Bazel's link misses them, that is read and brought to the
  review, not mended with an option CMake does not give.
- [x] **Step 5 [GitHub]**: both Windows places with `-f
  patterns='//engine/bazel/... //engine/tests/...'`, once a flavour: `-f
  flavor=dev` (the default), `debug` and `release` → the flags tests,
  `conversion` failing and its control building, the `asan` canary failing
  with "ERROR: AddressSanitizer: heap-buffer-overflow" in `dev`, the
  `msvc_leak` canary failing with its report in `debug`, and cpptrace's
  test, all pass.
- [x] **Step 6**: the Mac's by-change tier and both Linux places by change →
  green (the flags' macOS and Linux branches unchanged: their tests say
  so).
- [x] **Step 7: Commit**: `build: MSVC's flags under Bazel (#106)`.

### Task 5: The groups on Windows, by change

**Files:**

- Modify: `engine/src/raw/BUILD.bazel` (sources by place: on Windows
  `stack_walk_windows.cpp` in place of `signal_stack.cpp`, no `blas.cpp` or
  `lapack.cpp`, `psapi` linked; `test_blas` and `test_lapack` out there),
  `engine/src/crash/BUILD.bazel` (`handler_windows.cpp` in place of
  `handler.cpp`; the tests `test_report_directory.cpp` and
  `test_handler_windows.cpp`), `engine/src/gram/BUILD.bazel`,
  `engine/src/linalg/BUILD.bazel`, `engine/bazel/blas/BUILD.bazel`
  (incompatible on Windows), `engine/bazel/group.bzl` (`srcs`, `hdrs` and
  `tests` may be a `sq_by_place` select; the test arguments by place and
  flavour: `~[dies]` in `dev` on MSVC, as CMake's ARGS; `SQ_TEST_PROGRAM_COPTS`
  on every test program; `//engine/tests/msvc:leak_check` linked into every
  test program in `debug` on Windows; the `leaks_*` and coverage targets
  incompatible on Windows), `engine/bazel/tidy.bzl` and
  `engine/bazel/checks.bzl` (`SQ_NOT_ON_WINDOWS` on every test tagged
  `check`), `engine/bazel/tests/BUILD.bazel` (`sandbox_test`,
  `report_lines_*`, the Mach-O and ELF readers incompatible on Windows),
  `BUILD.bazel` (the cover test's reason for the five Windows sources: built
  on Windows now, no clang-tidy unit there, ruling 9),
  `.github/workflows/bazel.yml` (the tests' filter on Windows
  `-full,-check`; the skip check reads `skipped_on_windows.txt` on Windows)
- Create: `engine/bazel/skipped_on_windows.txt` (its header as Linux's,
  section `[change]`), `engine/bazel/tests/windows_checks_test.py` (reads
  `engine/bazel/checks.bzl`, `tidy.bzl` and `validate.bzl` as declared data
  and holds that every rule call there whose `tags` hold `"check"` takes its
  `target_compatible_with` from `sq_check_compatibility()`, the one function
  in `platforms.bzl` that adds `SQ_NOT_ON_WINDOWS` to what the caller gives;
  a test cannot run `bazel query`, so the macros' text is what it reads, as
  `one_home_test` reads the Bazel files)
- Test: every group's `<g>_test` and `<g>_args_test` on the runners;
  `//engine/bazel/tests:windows_checks_test` and `one_home_test` on the Mac

**Interfaces:**

- Consumes: tasks 1 to 4.
- Produces: `bazel test --config=ci --test_tag_filters=-full,-check
  <CXX_WINDOWS>` green on Windows; `skipped_on_windows.txt`'s `[change]`
  section, which 8b extends.

- [x] **Step 1: Write the failing tests**: `windows_checks_test` (on the Mac:
  a stand-in macro file with a `check` rule call that sets its own
  `target_compatible_with` fails it, by its cases file, as `full_rows_test`'s
  stand-in); `one_home_test` holds that the skip lists are two files of one
  scheme, read by one check.
- [x] **Step 2: Run** → `windows_checks_test` fails (no macro calls
  `sq_check_compatibility()` yet).
- [x] **Step 3: Write** the groups' Windows sources, the incompatibilities,
  the constant on the checks, the workflow's filter. Each group's
  `<g>_args_test` on Windows holds its lines to the MSVC branch of
  `flags.bzl`, as on macOS and Linux.
- [x] **Step 4: Run** the Mac tests → pass; the Mac's by-change tier → the
  same count as before plus the new tests, and no Mac or Linux skip list
  line changed.
- [x] **Step 5 [GitHub]**: both Windows places by change with the default
      patterns, `CXX_WINDOWS` (ruling 19: the module, the extension, DuckDB's
      step and the Python-run tests wait for 8b) → the analysis round clean,
      every group's test passes in `dev`, with AddressSanitizer. The skip check
      prints every test skipped as incompatible; each becomes a line of
      `[change]` with its reason, or is read as a test the stage lost and fixed.
      Write the run ids, times, the tests' count.
- [x] **Step 6: Break on purpose [GitHub]**: a scratch commit (`test: break
  the Windows handler on purpose (#106)`) making `handler_windows.cpp`'s
  filter return before it writes the report → crash's test fails on both
  Windows places alone (macOS and Linux do not compile the file); reverted,
  checked exact, the next run green.
- [x] **Step 7: Commit**: `build: the groups' tests on Windows under Bazel
  (#106)`.

### Task 6: Checkpoint: today's first stage under Bazel

**Files:**

- Modify: `engine/bazel/full.sh` (`--place windows`: rows `dev`, `debug`,
  `release` over `CXX_WINDOWS`, each `--test_tag_filters=-check`, `dev`
  among them, ruling 12; the module's and the Python tests' patterns join
  `dev` and `release` in task 10; the load column `n/a` where `uptime` is
  not found, as in Git's bash; `NO_ROW`'s `debug` line reworded, "no proof
  runs it on macOS or Linux"),
  `engine/bazel/tests/full_rows_test.py` (Windows' rows held to the
  flavours MSVC builds; Windows' `dev` row filters `-check`, where macOS's
  and Linux's run every check; a stand-in row of `tsan` on Windows fails
  it),
  `engine/bazel/skipped_on_windows.txt` (`[dev]`, `[debug]`, `[release]`),
  `.github/workflows/bazel.yml` (`tier=full` on Windows runs `full.sh
  --place windows`; the `today` job on Windows, task 4's form, now also
  builds and runs today's engine tests, `just test local engine
  preset=<p>` for `release`, `debug` and `dev`, each run whatever another
  gave, with its JUnit files and the module's `.pyd`, `.pdb` and `.map`
  paths (`build/*/*.pyd`, `build/*/*.pdb`, `build/*/*.map`) in its
  artifact on Windows, Linux's `.so` paths on Linux),
  `docs/architecture/testing.md` (Windows under Bazel,
  until part 7), `docs/plans/2026-12-03-bazel.md` ("Part 8a, as built", the
  run table, "Measured", the two twins' lists)
- Test: `//engine/bazel/tests:full_rows_test`; the runs below

- [x] **Step 1: Save the reference list.** From the log of run 46355408635
  (`gh run view 46355408635 --log`), its `verify-windows-engine` part: each
  CTest test each preset (`release`, `debug` with the leak check, `dev`)
  ran on each runner, into the index plan under "Part 8a, as built" (one
  list; the two runners' differences, if any, named). Runs 46337537636 and
  46338377901, the first green, are named beside it as the stage's start
  (no leak check then).
- [x] **Step 2: Write the failing test**: `full_rows_test`'s Windows case;
  run it → fails (no Windows rows).
- [x] **Step 3: Write** the rows and the workflow's full tier on Windows;
  run `full_rows_test` → passes.
- [x] **Step 4 [GitHub]**: both Windows places with `tier=full -f
  today=true` → every row green; the skip check exact on each row; the
  `today` job gives today's CTest list on today's tree (its failures
  written, not fixed: the CMake build is not changed). Then by change twice
  with nothing changed between (the second warm): write each run's minutes,
  the entry's size and the cache's usage (ruling 13).
- [x] **Step 5: The twins.** Each test of step 1's list, and of the `today`
      job's list where it differs (a test added since 2026-11-30), beside its
      Bazel twin in the runs of step 4 (a group's program, by its test cases'
      count from its log; the canaries; `conversion` and its control), or a line
      saying why it is gone. A test with neither is the stage not met: the part
      stops (the stop rule).
- [x] **Step 6: Commit**: `ci: the first Windows stage under Bazel, in full
  (#106)`, and `docs: part 8a of the move to Bazel, as built (#106)`.

If stage 1 is not green on both places in both tiers, and nothing in this
plan's reach makes it so, part 8 stops here: the main session writes what
was found under "Waiting on Tomas" in the index plan and in `HANDOFF.md` and
asks him (the stop rule). 8b does not start.
