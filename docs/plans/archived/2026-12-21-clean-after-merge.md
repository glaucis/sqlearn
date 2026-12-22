---
type: task
tags: [caches, stores, bazel, disk-cache, linux-vm, windows-vm, parallels, container, loop, clean]
summary: "Plan for `just clean merged`: after a merge into main has passed `just loop` on the three machines, empty Bazel's disk cache on each, keep main's build, and give the VM disks' freed space back to the Mac."
related: [docs/architecture/stores.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/adr/0094-a-recorded-pass-lets-the-hooks-skip.md, validation/_stores.py, validation/_linux_vm.py, validation/_windows_vm.py, validation/_passes.py]
qmd: {metadata: {type: task, tags: [caches, stores, bazel, disk-cache, linux-vm, windows-vm, parallels, container, loop, clean], archived: false}}
mdindex: [qmd=e18159]
---
# Clean after a merge: `just clean merged`

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command, run after a merge into `main` has passed `just loop` on
macOS, Linux arm64 and Windows arm64, that removes what `main`'s build no longer
needs on all three machines and gives the space back to the Mac.

**Architecture:** On each machine Bazel's output base already holds `main`'s
whole build once the loop has passed, so the disk cache (`bazel-disk/`, content
addressed, never split by branch) can be emptied without any rebuild of `main`.
The Mac empties its own, then runs the same step inside the Linux machine and
the Windows VM, then gives their disk files' freed blocks back to the Mac (TRIM
for the Linux volume, `prl_disk_tool compact` for the Windows disks). The
command refuses unless the checked-out tree is `main`'s and passed on all three.

**Tech Stack:** Python under `validation/` (`uv run`), `just`, Apple
`container`, Parallels' `prlctl` and `prl_disk_tool`, Bazel.

**Spec:** this conversation's design (2026-12-21, Tomas: "after we locally merge
all to main, we run that loop on all 3 os, after that purge all caches we do not
need and keep just main latest one"; "Yes, write the plan"), as measured below.

## Measured before the plan (2026-12-21)

About 193 GB on the Mac is sqlearn's: the Windows VM 108.1 GB (`C:` 51.9, `D:`
53.7, suspended memory 2.5), the Linux machine 45.8 GB (its cache volume 39.1 GB
allocated of 60 GB, a sparse `volume.img`), `sqlearn_cache` 35.5 GB (disk cache
13.0, the one output base 12.5, downloads 4.7, uv 3.1, pixi 2.2), the checkout
4.1 GB. Three are past their bounds on
[the stores page](../../architecture/stores.md): the Mac's root (30 GB), the
Linux volume (root 25 GB inside it), Windows `D:` (root 25 GB and the clone).
The Mac's output root holds one output base, the main checkout's, so no branch
leaves an output base behind; the disk cache is the part that grows with old
builds. On GitHub the cleaning already keeps only `main`'s newest entry a place
and drops a deleted branch's (ADR 0095): this plan leaves GitHub alone.

## Global Constraints

- Every store keeps an owner, a bound and a cleaner on
  `docs/architecture/stores.md`, changed in the commit that changes the cleaner
  (ADR 0082).
- No command runs a benchmark; the command measures sizes only (`du`-style, as
  `validation/_stores.size`).
- Nothing needs the network: the command calls no GitHub API.
- The machines run one at a time under `_linux_vm.lock_path()`'s lock, as every
  machine command does (ADR 0092).
- Every refusal and failure says what happened and a `Fix:` line; no traceback
  reaches the user (ADR 0065).
- `dry=yes` says what would run and runs, deletes and starts nothing.
- Branches are never deleted by it: they stay until Tomas says (HANDOFF).
- British English in prose, American spelling in identifiers (ADR 0010).

## Review Focus

1. **A Bazel server still running over the disk cache** while it is emptied:
   the command shuts this checkout's server down first and refuses when another
   checkout's server is alive (Task 1's test).
2. **The VM found running** (Tomas may be using Windows): it is not shut down,
   its cache is still emptied, its disks are not compacted, and a `Fix:` line
   says so (Task 3's test).
3. **A tree that passed but is not `main`'s**, or uncommitted work over a
   passed tree: refused before anything is removed (Task 4's tests).
4. **A machine down or its service stopped** (exit 125): the Mac's part stays
   done, the rest is named as not done, the exit is non-zero (Task 4's test).
5. **Ctrl-C during a compaction or inside a machine**: the machine is left as
   the existing clean leaves it (`_put_back`), and the exit is 130 (Task 3
   reuses `clean`'s handling; its test).

## Task 0: The trial (no code kept)

Two facts decide Tasks 2 and 3, and neither is known. Run by hand, on Tomas's
go-ahead (it empties the machines' disk caches; their output bases stay, so no
recompile is expected: the next loop shows it).

- [x] **Linux**: note `du -k volume.img` on the Mac; inside the machine remove
  the cache root's `bazel-disk/`, run `fstrim -v <cache root>`; stop the
  machine; `du -k volume.img` again. Record whether the allocation fell by
  about the bytes removed. If `fstrim` is refused (no discard through
  `container`'s virtio block device), record that, and try once with the volume
  deleted and made again (`container volume delete sqlearn-linux-cache`, the
  next run makes it): record its cost (the cold compile's minutes).
- [x] **Windows**: note `du -k` of both `.hdd` folders; inside, remove
  `D:\sqlearn_cache\bazel-disk`, run `Optimize-Volume -DriveLetter D -ReTrim`
  (ReFS Dev Drive) and `-DriveLetter C -ReTrim`; shut the VM down
  (`prlctl stop "Windows 11"`); `prl_disk_tool compact --hdd <disk>` for each;
  `du -k` again. Record each disk's change, with and without the ReTrim if the
  first gave nothing.
- [x] Write both results under "Trial results" below and set Tasks 2 and 3's
  "give back" step to what worked; commit the plan alone.

### Trial results

Run 2026-12-21, on his "Yes, run the trial". Sizes are the Mac's allocation
(`du -k`), in GB of 10^9 bytes.

- **Linux: the volume gives its space back, with `fstrim` from outside the
  machine.** Inside, the cache root held 30 GB (`bazel-disk/` 14, the output
  base 12, downloads 3, pixi 1.8) and the volume 39.1 GB on the Mac: 9 GB freed
  over time had never been given back. `bazel-disk/` removed (0.3 s): 17 GB
  used inside, the Mac still 39.1. `fstrim` inside the machine is refused
  ("FITRIM ioctl failed: Operation not permitted"), as root too: the machine
  runs without `CAP_SYS_ADMIN`, and `--cap-add` is not an option of `exec`. A
  one-off container over the volume, the machine stopped, works:
  `container run --rm --user 0 --cap-add CAP_SYS_ADMIN -v
  sqlearn-linux-cache:/v <the machine's image> fstrim -v /v` trimmed 42.9 GiB
  and the volume fell to **18.0 GB (21.1 GB freed)**. The device passes discard
  (`/sys/block/vdg/queue/discard_max_bytes` 64424509440). Without `--user 0`
  the image's default user has no capabilities and is refused the same way.
  Deleting the volume was not needed.
- **Windows: only after a restart does ReFS give the space up.** Before:
  `C:` 51.9 GB, `D:` 53.7 GB on the Mac. `D:\sqlearn_cache\bazel-disk`
  (17.8 GB) removed in 9.5 s; `Optimize-Volume -ReTrim` on `D:` (ReFS said
  28.9 GB used) and `C:` (42.2 GB used); the VM shut down; `prl_disk_tool
  compact` on each (7 to 9 s): `C:` 46.7, `D:` 48.5 GB, about 5 GB each. The
  running VM's online compaction gave nothing in 3 minutes. After a start,
  ReFS reported 12.8 GB used on `D:` (it frees deleted blocks lazily, until a
  restart); a second ReTrim, shut down, compact: **`D:` 35.8 GB (17.9 freed),
  `C:` 46.7 GB (5.2 freed)**, and the suspended memory (2.5 GB) gone with the
  shut-down. `D:` still holds 23 GB more on the Mac than ReFS uses inside:
  untried, whether a further restart and compaction gives more.
- **Freed in all: about 46.7 GB** (Linux 21.1, Windows 25.6), the Mac's own
  cache root untouched. The VM is left stopped, the Linux machine stopped.

So Task 2 gives back with the one-off `fstrim` above, the machine stopped; Task
3's order is: remove the disk cache, **restart** the VM, ReTrim `D:` and `C:`,
shut it down, compact both disks.

## Task 1: Empty a machine's disk cache

**Files:**

- Modify: `validation/_stores.py` (beside `trim_root`; `cli` gains
  `--empty-disk-cache`)
- Test: `tests/validation/test__stores.py`

**Interfaces:**

- Produces: `empty_disk_cache(root: Path, *, output_root: Path | None = None,
  shutdown: Callable[[Path], int] = _bazel_shutdown) -> list[Path]` and the CLI
  word `--empty-disk-cache`, which the machines run inside themselves.

- [x] **Step 1: Write the failing tests**:
  `test_empty_disk_cache_removes_every_entry` (a fake `bazel-disk/ac` and `cas`
  with files of any age, the newest among them: after the call `bazel-disk/`
  holds nothing and the returned list names it);
  `test_empty_disk_cache_keeps_the_output_base_and_downloads` (`bazel/<hash>/`
  and `bazel-repo/content_addressable/` untouched, byte for byte);
  `test_empty_disk_cache_shuts_this_checkouts_server_down` (the fake
  `shutdown` called once with the checkout whose output base records it);
  `test_empty_disk_cache_refuses_while_another_checkouts_server_runs` (a
  second output base whose `server/server.pid.txt` names a live pid and whose
  `DO_NOT_BUILD_HERE` names another existing path: raises `ValueError` with a
  `Fix:` line naming `bazel shutdown` in that checkout, nothing removed).
- [x] **Step 2: Run** `uv run --locked pytest
  tests/validation/test__stores.py -k empty_disk_cache` — four FAIL, the
  function missing.
- [x] **Step 3: Implement** `empty_disk_cache`: judge live servers with
  `_alive` over `_children(output_root)`, call `shutdown(checkout)` for the
  current checkout's (`_bazel_shutdown` runs `tools/bin/bazel shutdown` in it),
  then remove `root / BAZEL_DISK_CACHE` whole (`_removed`); `cli`'s
  `--empty-disk-cache` prints each path removed and the bytes freed, and turns
  `ValueError` into its message and exit 2.
- [x] **Step 4: Run** the four tests, then `just test local python` — PASS.
- [x] **Step 5: Commit** `feat(stores): empty a machine's Bazel disk cache`.

## Task 2: The Linux machine's part

**Files:**

- Modify: `validation/_linux_vm.py`
- Test: `tests/validation/test__linux_vm.py`

**Interfaces:**

- Consumes: `--empty-disk-cache` (Task 1).
- Produces: `empty_inside(root: Path) -> int`: under the machines' lock, start
  the machine as `run` does, run
  `python -m validation._stores --empty-disk-cache` in it, stop the machine,
  then give the volume back by a one-off container over it, the machine's
  image, as root with `CAP_SYS_ADMIN`, running `fstrim -v` (Task 0 gives the
  command; `exec` in the machine is refused the trim); returns 0, the step's
  code, `MACHINE_DOWN` or `STOPPED`.

- [x] **Step 1: Write the failing tests** with `_container` faked, as the file's
  other tests do: `test_empty_inside_runs_the_empty_then_the_give_back` (the
  empty by exec, the stop, then the one-off trim run, in that order);
  `test_empty_inside_stops_the_machine_when_the_empty_fails` (its code
  returned, the stop still called); `test_empty_inside_reports_a_machine_down`
  (125, nothing run).
- [x] **Step 2: Run** them — FAIL, `empty_inside` missing.
- [x] **Step 3: Implement** `empty_inside` from `run`'s pieces (`_held`,
  `_ready`, `_in_the_machine`, `_stop`), no new way to start or stop.
- [x] **Step 4: Run** the tests and `just test local python` — PASS.
- [x] **Step 5: Commit** `feat(linux-vm): empty the machine's disk cache and
  give the volume back`.

## Task 3: The Windows VM's part

**Files:**

- Modify: `validation/_windows_vm.py`
- Test: `tests/validation/test__windows_vm.py`

**Interfaces:**

- Consumes: `--empty-disk-cache` (Task 1); `_woken`, `_answering`, `_ended`,
  `_stop_vm`, `_compact` (existing).
- Produces: `empty_and_compact(root: Path, *, dry: bool = False) -> int`: as
  `clean`, with `TRIM` replaced by the empty, then a restart of the VM (ReFS
  frees the deleted blocks only then, Task 0), `Optimize-Volume -ReTrim` on `D:`
  and `C:`, then the VM **shut down** whatever state it was found in but
  running, its disks compacted, and left stopped; a VM found running is emptied
  but neither shut down nor compacted, said with
  `Fix: shut Windows down (prlctl stop "Windows 11"), then just clean merged`.

- [x] **Step 1: Write the failing tests** with `prlctl`, `ssh` and
  `prl_disk_tool` faked as the file's `clean` tests do:
  `test_empty_and_compact_shuts_a_suspended_vm_down_and_compacts_both_disks`;
  `test_empty_and_compact_leaves_a_running_vm_running` (no stop, no compact, the
  `Fix:` line said, exit 0); `test_empty_and_compact_stopped_by_a_signal` (130,
  the VM put back as `_put_back` does).
- [x] **Step 2: Run** them — FAIL.
- [x] **Step 3: Implement** by giving `clean`'s body a parameter for the inside
  step and the put-back rule, so `clean` and `empty_and_compact` share it; the
  compaction stamp (`COMPACT_STAMP`) written as `_compact` writes it.
- [x] **Step 4: Run** the new tests, the file's existing `clean` tests, and
  `just test local python` — PASS.
- [x] **Step 5: Commit** `feat(windows-vm): empty the VM's disk cache, shut it
  down and compact its disks`.

## Task 4: `just clean merged`

**Files:**

- Create: `validation/_merged.py`
- Modify: `validation/_command.py` (the type `merged` of `clean local`),
  `just/stores.just` (the comment and `_clean-merged`)
- Test: `tests/validation/test__merged.py` (new; its Bazel target beside
  `test__stores`'s, and `test__bazel_runs`' count if it counts targets)

**Interfaces:**

- Consumes: `_passes.working_tree`, `_passes.passed`, `_loop.EVERY`,
  `empty_disk_cache` (Task 1), `_linux_vm.empty_inside` (Task 2),
  `_windows_vm.empty_and_compact` (Task 3).
- Produces: `clean_merged(root: Path, *, dry: bool = False) -> int` and the
  table it prints: each store (the Mac's cache root, the Linux volume's
  allocation, each Windows disk) with its size before, after, and freed.

- [x] **Step 1: Write the failing tests**, the machines faked:
      `test_clean_merged_refuses_off_main` (HEAD on a branch: exit 2,
      `Fix: git switch main`, nothing called);
      `test_clean_merged_refuses_uncommitted_work` (working tree differs from
      HEAD's tree); `test_clean_merged_refuses_a_tree_not_passed_everywhere`
      (passed on macOS and Linux alone: exit 2, `Fix: just loop`);
      `test_clean_merged_runs_mac_then_linux_then_windows`;
      `test_clean_merged_goes_on_when_a_machine_is_down` (Linux 125: Windows
      still runs, the summary names Linux as not cleaned, exit 1);
      `test_clean_merged_dry_runs_nothing`.
- [x] **Step 2: Run** `uv run --locked pytest tests/validation/test__merged.py`
  — FAIL, the module missing.
- [x] **Step 3: Implement** `clean_merged`; `_command.py` routes `clean local
  merged` to it (no depth, no other type beside it); the recipe's comment in
  `just/stores.just` describes it in the file's style.
- [x] **Step 4: Run** the tests, `just test local python`, `just check local
  all`, `just dry=yes clean merged` (lists the three parts, starts
  nothing) — PASS.
- [x] **Step 5: Commit**
      `feat(clean): just clean merged, after a merge's loop`.

## Task 5: The documents

**Files:**

- Create: `docs/adr/0105-clean-after-a-merge.md` (the decision: when it runs,
  what it removes and keeps, why the disk cache and not the output base, the
  trial's results, the cost of the next cold build), listed in
  `docs/adr/index.md`
- Modify: `docs/architecture/stores.md` (the cleaner column of `bazel-disk/`,
  `sqlearn-linux-cache`, `hdd0`, `hdd1`), `docs/architecture/workflow.md` (after
  a merge into `main`: `just loop`, then `just clean merged`),
  `GLOSSARY.md` only if a new term is used, `HANDOFF.md`
- [x] **Step 1:** Write them; `just fmt local all`; `just check local links`
  and `just check local all` — PASS.
- [x] **Step 2: Commit** `docs: clean after a merge (ADR 0105)`; then move this
  plan to `docs/plans/archived/` in the work's last commit.

## Task 6: The first real run (on Tomas's word)

- [x] Run 2026-12-22 (his "feel free to run just clean merged"): `just loop` on
      `main` passed on the three (macOS 110 s, Linux arm64 254 s, Windows arm64
      317 s; Linux's compile 16 s and Windows' 34 s, no DuckDB rebuilt after the
      disk caches were emptied by hand); `just clean merged` exited 0, both
      machines left stopped; its table, the caches having been emptied the day
      before: the Mac's root 22.6 to 22.5 GB, the Linux volume 17.7 to 16.2,
      Windows `C:` and `D:` unchanged (40.3, 17.4), 1.7 GB in all.
      `just verify local` after it: 39 s, nothing rebuilt; every check passed
      but `vulnerabilities`, two docutils advisories published that night (fixed
      in 0.23.1), not this work's.

## The rulings, Tomas's to overrule

- A command of its own, not part of `just loop`: the loop keeps its meaning,
  and an agent runs the clean after a merge's loop on his word.
- The Windows VM is left **stopped** after the clean, not suspended: only a
  stopped VM's disks can be compacted; the next run starts it (a cold boot,
  about a minute).
- Bazel's downloads (`bazel-repo`), uv's and pixi's caches stay: bounded by the
  locks, they are what a cold build would fetch again.
- GitHub's caches are left to the cleaning that already keeps `main`'s newest.

## Open questions

None: Task 0's two unknowns are answered by the trial, not by Tomas.
