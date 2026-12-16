---
type: task
tags: [windows, arm64, parallels, build-loop, bazel, ssh, dev-drive, vm]
summary: "Implementation plan, part 4 of the build loop: run GitHub's Windows test selection in a Parallels Windows 11 arm64 VM from the Mac via `just test windows-vm`, covering VM setup, a probe, snapshot transfer, the run driver, stores and ADR 0092."
related: [docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-10-build-loop.md, docs/architecture/setup.md, docs/architecture/stores.md, docs/architecture/testing.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/adr/index.md, validation/_windows_vm.py, validation/_command.py, validation/_words.py, validation/_stores.py, tests/validation/test__windows_vm.py]
mdindex: [type=0ebb42, tags=4f36d2, summary=d3b075, related=c39959, qmd=03536b]
qmd: {metadata: {type: task, tags: [windows, arm64, parallels, build-loop, bazel, ssh, dev-drive, vm], archived: true}}
---

# Part 4: Windows arm64 on the Mac, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** `just test windows-vm <types>` runs GitHub's Windows selection in the
Windows 11 arm64 VM of Parallels on this Mac, resumed for the run and suspended
after, so a Windows failure shows before a push instead of a GitHub run.

**Architecture:** the VM "Windows 11" (Parallels 27.1, Windows 11 26H2 arm64,
today 4 cores, 6 GB, one 256 GB disk, suspended) gains a second virtual disk
formatted as a Dev Drive (`D:`, ReFS, Defender on in its performance mode).
Its checkout is a clone at `D:\src\sqlearn`, never the Mac's folder: Bazel
does not work on a shared folder (slow, and no junctions). Each run carries the
Mac's working files across as one git object, `git stash create` (or `HEAD`
when the tree is clean), pushed by the Mac over SSH into one ref of the VM's
clone (`git push`, only the missing objects travel), then checked out detached:
the Mac's branch, index and stash are untouched, and no folder of the Mac is
shared with the VM. Its caches are `D:\sqlearn_cache`, the Mac's
layout. A new `<where>` of `just`, `windows-vm`, stops the Linux machine if it
runs (one VM at a time), resumes Windows, runs `just <task> local <types>` in
it over SSH (Windows' own OpenSSH server, a key of its own on the Mac), and
suspends it, under the lock part 3 made. Task 2's probe proves this
before any of it is built.

**Tech Stack:** Parallels Desktop 27.1 (`prlctl`: `resume`, `suspend`,
`set`; `exec` only to set the machine up), Windows 11 arm64 with its OpenSSH
server, MSVC (Visual Studio Build Tools with the
arm64 compilers and the Windows SDK, the versions GitHub's `windows-11-arm`
image has), Git for Windows (its bash is Bazel's shell there, as on GitHub),
uv and just at the versions `bazel.yml` and the prepare action pin, Bazel
9.3.3's `bazel.exe` by `tools/fetch.sh`; Python 3.12 under uv for the driver,
pytest with a stand-in `prlctl`.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md):
"Windows arm64 in Parallels", "Windows arm64 in every loop, after Linux", "Each
machine keeps its own caches", "Three rules for the plan" (rule 1: Windows held
to exactly what GitHub's Windows runs today), "The agent's calls" (the VMs'
setup). **Index:** [the index plan](2026-12-10-build-loop.md), part 4.

## Global constraints

The index plan's, and these from the spec and part 3:

- Every download and every install in Windows, the Dev Drive and Parallels'
  settings: Tomas gave his word for all of task 1 on 2026-12-11, while away
  ("they will have to set it all up"). The agent runs them itself, from
  official sources only (Microsoft, winget, the tools' own GitHub releases),
  and records each with its version and size. Formatting touches only the new,
  empty (RAW) disk, never disk 0. Nothing beyond task 1's list without his
  word.
- The VM: 6 cores and 8 GB while it runs (the spec), one VM at a time: the
  Linux machine is stopped before Windows resumes; Windows is suspended after
  each run, its Bazel server kept warm inside.
- Windows is held to exactly what GitHub's Windows runs today, its known gaps
  kept: no wheel, the two collection errors, `wrapper_test`'s race,
  `engine/bazel/skipped_on_windows.txt`, the tag filter `-full,-check`
  (`bazel.yml`). Closing them stays #89's work.
- Nothing the VM does changes what the Mac's commands see: the Mac reaches the
  VM by SSH, never the reverse (no shared folder, no key of the Mac's in the
  VM); the Mac's branch, index, stash and files untouched.
- Bazel works on `D:` alone: the checkout and the caches.
- Every store on `docs/architecture/stores.md` with owner, bound and cleaner
  (ADR 0082), in the commit that makes it.
- A new ADR, 0092, records Windows arm64 on the Mac (amending 0083 again, as
  0091 did for Linux) when it is built (task 6).

## The questions task 2 settles

1. SSH drives Windows (Tomas's question, the controller's ruling of
   2026-12-11: no RAM or build time saved, but exit codes, streamed output and
   the user's own environment, where `prlctl exec` runs as SYSTEM). The probe
   confirms: the exit code comes back, output streams, Ctrl-C on the Mac stops
   the remote command, the connection is back within seconds of a resume, and
   how the Mac learns the VM's address (`prlctl list -i`'s IP, or a fixed
   one). If SSH fails one of these, say so and fall back to `prlctl exec
   --current-user`.
2. How the code crosses: `git push` over SSH of the `git stash create` object
   into a ref of the VM's clone; the submodules' commits from their upstreams
   (or pushed too where the VM cannot reach them); time it for a one-line
   change.
3. What Windows needs installed to pass GitHub's Windows selection: MSVC's
   arm64 tools and SDK (which versions GitHub's `windows-11-arm` has), Git for
   Windows, uv, just, anything `just runner tools arm64` and `bazel.yml`'s
   Windows steps set (`BAZEL_SH`, the home `.bazelrc` from
   `engine/bazel/windows_runner.bazelrc`, the short output root `C:/sqb`
   becoming a `D:` path), and the sizes of each download.
4. The Dev Drive: its size, ReFS, Defender's performance mode, `fsutil devdrv`
   trust; whether Bazel's output root and the clone both fit on it, and whether
   junctions work there.
5. How long: a cold `just test local engine` in Windows, then one changed line
   of `engine/src/core/error.cpp` carried across and rebuilt; resume and suspend
   times.
6. Memory: what Parallels holds while Windows runs, and after `suspend`.

## Review focus

The inputs the spec implies and no task below would otherwise meet, most
likely first; each has its test in the task named:

1. The Mac's working tree with uncommitted changes, untracked files and a
   staged part: the VM builds exactly those files, and the Mac's index and
   stash are unchanged after (task 4, `test_the_snapshot_leaves_the_mac_alone`).
2. The Linux machine running when Windows is asked for: it is stopped first,
   never both up (task 5, `test_windows_stops_the_linux_machine_first`).
3. Parallels absent, the VM missing, or the VM shut down rather than suspended:
   refused or started with a `Fix:` line, never a traceback (task 5,
   `test_windows_vm_without_parallels_refuses`).
4. A failure, a Ctrl-C or a signal: the VM suspended all the same, the exit
   code passed back, as part 3's machine does (task 5, its signal tests).
5. A submodule moved on the Mac (a pin bump): the VM's clone takes it (task 4,
   `test_a_moved_submodule_crosses`).

---

### Task 1: Tomas's steps: the VM's settings, the Dev Drive, the installs

**Files:**
- Modify: `docs/architecture/setup.md` (a section "The Windows machine": each
  step as he ran it or approved it)

- [x] **Step 1: Ask Tomas** for the written list, each with its size and cost:
      the VM shut down once and set to 6 cores and 8 GB (`prlctl set`); a second
      virtual disk added (`prlctl set --device-add hdd`, its size); in Windows,
      the disk formatted as a Dev Drive `D:` and trusted, Defender's performance
      mode on for it; Windows' OpenSSH server, started at boot, with a key made
      for it on the Mac (`~/.config/sqlearn/windows_vm_key`, ed25519, no
      passphrase, outside `~/.ssh`, which his settings deny to agents, its
      public half in the Windows user's authorized keys, password login off);
      Visual Studio Build Tools with the arm64 MSVC and the Windows SDK, Git for
      Windows, uv and just. He gave his word for all of it (Global constraints):
      the agent runs each step itself and records it.
- [x] **Step 2: Record** each version, size and command in the section.
- [x] **Step 3: Commit**: `docs: the Windows machine's setup`.

### Task 2: The probe

**Files:**
- Modify: `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 4),
  this plan's tasks 3 to 6 if an answer changes them; scratch scripts in the
  scratchpad

- [x] **Step 1: Answer questions 1 to 4**, each with the command that showed it.
- [x] **Step 2: Clone to `D:\src\sqlearn`**, `bash tools/fetch.sh`, then
  `just test local engine` in Windows; time question 5, the load recorded.
- [x] **Step 3: Question 6**, the memory.
- [x] **Step 4: Write the answers under "Measured"**; if one breaks the design
  of tasks 3 to 6, say what and propose, for the controller to rewrite them.
- [x] **Step 5: Leave the VM suspended**; commit the docs:
  `docs: the Windows machine's probe`.

### Task 3: The VM's definition

**Files:**
- Create: `validation/_windows_vm.py` (`VM_NAME = "Windows 11"`, the clone's
  path `D:\src\sqlearn`, the cache root `D:\sqlearn_cache`, the SSH host
  alias and key, the command form task 2 chose)
- Test: `tests/validation/test__windows_vm.py` (listed in the Windows skip list
  as its neighbours are)

**Interfaces:**
- Produces: `VmSpec` (a frozen dataclass: `name`, `clone`, `cache_root`,
  `ssh_host`, `ssh_key`); `exec_args(spec, command: Sequence[str]) ->
  list[str]` (an `ssh` argument list);
  `resume_args`, `suspend_args`, `state(spec) -> str` from `prlctl list -i`.

- [x] **Step 1: Write the failing tests**:
      `test_the_clone_and_caches_lie_on_the_dev_drive`,
      `test_every_command_runs_as_the_user` (per task 2's answer),
      `test_the_state_is_read_from_prlctl`.
- [x] **Step 2: Run them and see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the Windows machine's definition`.

### Task 4: The snapshot crosses

**Files:**
- Modify: `validation/_windows_vm.py` (`snapshot(root: Path) -> str`: `git
  stash create`, or `HEAD` when clean, with untracked files included by a
  temporary index, never the real one; `carry(spec, commit)`: the Mac pushes it
  over SSH into one ref of the VM's clone, which checks it out detached,
  submodules updated)
- Test: `tests/validation/test__windows_vm.py`

**Interfaces:**
- Produces: `snapshot`, `carry`; the Mac's `.git/index`, `refs/stash` and
  working files byte for byte unchanged.

- [x] **Step 1: Write the failing tests** on scratch repositories:
  `test_the_snapshot_holds_staged_unstaged_and_untracked_files`,
  `test_the_snapshot_leaves_the_mac_alone` (index bytes, `git stash list`, the
  files), `test_a_clean_tree_crosses_as_head`, `test_a_moved_submodule_crosses`.
- [x] **Step 2: Run them and see them fail; implement; see them pass.**
- [x] **Step 3: Commit**: `feat: the Mac's working files cross to Windows`.

### Task 5: `just <task> windows-vm <types>`

**Files:**
- Modify: `validation/_windows_vm.py` (`run(root, task, types, depth, dry) ->
  int`: take part 3's lock (`_linux_vm.lock_path()`), stop the Linux machine if
  it runs, resume Windows, carry the snapshot, `bash tools/fetch.sh` there, run
  `just <task> local <types> [depth]` with Windows' tag filter, suspend it,
  return the exit code; part 3's signal, dry and dead-machine rules),
  `validation/_command.py` and `validation/_words.py` (the new place; imported
  lazily, never at module level, so Windows itself imports `_command`)
- Test: `tests/validation/test__windows_vm.py`,
  `tests/validation/test__command.py`

- [x] **Step 1: Write the failing tests**, with a stand-in `prlctl` on PATH:
  `test_windows_vm_runs_the_same_command_inside`,
  `test_windows_stops_the_linux_machine_first`,
  `test_the_vm_is_suspended_after`, `test_a_failure_suspends_and_fails`,
  `test_control_c_suspends_and_gives_130`,
  `test_windows_vm_without_parallels_refuses`,
  `test_a_dry_run_calls_no_prlctl`, `test_one_vm_at_a_time` (the shared lock).
- [x] **Step 2: Run them and see them fail; implement; see them pass.**
- [x] **Step 3: Run** `just check local all`, `just verify local`, and once for
  real `just test windows-vm engine` (the Mac's `git status` unchanged after).
- [x] **Step 4: Commit**: `feat: just runs in the Windows machine`.

### Task 6: The stores, the clean, and ADR 0092

**Files:**
- Create: `docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md`, listed in
  `docs/adr/index.md`; 0083's status line names it
- Modify: `docs/architecture/stores.md` (the VM's disk images and the Dev
  Drive's, `D:\sqlearn_cache`, the clone, Parallels' suspend image: where,
  owner, bound, cleaner), `validation/_stores.py` (part 1's install-base check
  follows Windows' junctions, `Path.is_junction()`, the deferred finding of
  part 1), `validation/_windows_vm.py` (the clean inside runs against `D:`;
  the virtual disks compacted on the Mac by the daily clean, "the trimming
  scripted" of the index plan, with Parallels' own tool)
- Test: `tests/validation/test__windows_vm.py`,
  `tests/validation/test__stores.py`

- [x] **Step 1: Write the failing tests**:
  `test_an_install_base_behind_a_junction_is_served`,
  `test_the_vm_cleans_its_own_root`, `test_the_disks_are_compacted_when_due`.
- [x] **Step 2: Run them and see them fail; implement; see them pass.**
- [x] **Step 3: Write ADR 0092 and the stores page's rows.**
- [x] **Step 4: Commit**: `feat: the Windows machine's stores and its ADR`.

### Task 7: Measured, and the docs

**Files:**
- Modify: `docs/architecture/setup.md`, `docs/architecture/testing.md`,
  `CLAUDE.md` (the rule line of 0083 and 0091 names 0092: the Mac builds and
  tests macOS, Linux arm64 and Windows arm64; Linux x64 and Windows x64 on
  GitHub's runners), `docs/plans/archived/2026-12-10-build-loop.md` (part 4's
  row and "Measured"), `HANDOFF.md`

- [x] **Step 1: The pass mark**: `just test windows-vm` of GitHub's Windows
  selection passes, its known gaps as today; cold and warm, the load recorded.
- [x] **Step 2: An incremental rebuild**: one line of
      `engine/src/core/error.cpp` changed on the Mac, carried and rebuilt,
      timed, undone.
- [x] **Step 3: Resumed, run and suspended by `just`**: the times of each, and
  the memory while running and suspended.
- [x] **Step 4: The docs** as listed; `just fmt local all`,
  `just check local all`, `just verify local`.
- [x] **Step 5: Commit**: `docs: the Windows machine measured`, the index
  plan's part 4 row ticked in it.
