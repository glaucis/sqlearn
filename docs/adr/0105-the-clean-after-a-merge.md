---
type: adr
tags: [caches, stores, bazel, disk-cache, linux-vm, windows-vm, parallels, container, clean]
summary: "Accepted decision: after a merge into main has passed just loop on the three machines, `just clean merged` empties Bazel's disk cache on the Mac, the Linux machine and the Windows VM, keeps main's build, and gives the machines' freed space back to the Mac."
related: [docs/plans/archived/2026-12-21-clean-after-merge.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, docs/adr/0094-a-recorded-pass-lets-the-hooks-skip.md, docs/architecture/stores.md, validation/_merged.py, validation/_stores.py, validation/_linux_vm.py, validation/_windows_vm.py]
qmd: {metadata: {type: adr, tags: [caches, stores, bazel, disk-cache, linux-vm, windows-vm, parallels, container, clean], archived: false}}
mdindex: [qmd=c1554a]
---
# 0105: The clean after a merge

Status: accepted (2026-12-21). Tomas's idea, the same day: "after we locally
merge all to main, we run that loop on all 3 os, after that purge all caches we
do not need and keep just main latest one", and "it has to be command not
config. so it would be based on demand". Plan:
[2026-12-21-clean-after-merge.md](../plans/archived/2026-12-21-clean-after-merge.md),
with its trial's results. Amends
[ADR 0082](0082-every-store-has-an-owner-and-a-cleaner.md): four stores gain a
cleaner run on demand.

## Context

On 2026-12-21 about 193 GB of the Mac was sqlearn's, three stores past their
bounds: the Mac's cache root (35.5 GB against 30), the Linux machine's cache
volume (39.1 GB on the Mac, 30 GB used inside), the Windows VM's `D:` (53.7 GB
on the Mac). The daily clean trims each to its bound, oldest first, but the
bound itself is large, and two of the stores are disk images that never shrink
by themselves: a block freed inside a machine stays taken on the Mac.

Two facts make a stronger clean safe after a merge:

- **Each machine keeps one Bazel output base a checkout**, and once `just loop`
  has passed on `main`, it holds `main`'s whole build. The Mac's output root
  held one output base, the main checkout's.
- **Bazel's disk cache is addressed by content, never split by branch**: what it
  holds beyond the output base is what older builds left, read again only when
  a build goes back to them.

A "keep only what the run read" rule does not work: a warm `just loop` reads
almost nothing, since Bazel trusts its record of results without reading the
files, so that rule would remove `main`'s own build too.

## Decision

`just clean merged`, run on demand, never by itself:

1. **Refused** unless `main` is checked out, its working files are its last
   commit's, and that tree passed `just loop` on macOS, Linux arm64 and Windows
   arm64 (the record of passes, ADR 0094).
2. **The Mac**: Bazel's server of the checkout stopped, its disk cache removed
   whole; another checkout's running server refuses it (it may be building
   from the cache), and nothing then runs.
3. **The Linux machine**: the same, inside it; the machine stopped; then its
   cache volume trimmed by a one-off root container with `CAP_SYS_ADMIN` over
   the volume alone. `fstrim` inside the machine is refused, as root too: the
   machine runs without that capability, and `exec` cannot add one.
4. **The Windows VM**: the same, inside it; then shut down and started again,
   since ReFS gives deleted blocks up only after a restart; `Optimize-Volume
   -ReTrim` on `D:` and `C:`; shut down; both disks compacted on the Mac; left
   stopped. A VM found running may hold Tomas's own work: it is only emptied.
5. **Last**, a table of each store's size before and after.

It keeps every output base (`main`'s build), Bazel's downloads, uv's and
pixi's caches and the locked tools (bounded by the locks, not by branches), the
builds of the full tier's configurations (Tomas, 2026-12-21: "leave mull and
others"), and every branch. It takes no place, type or depth: as a type of
`clean local`, `clean local all` would run it, and it acts on all three
machines.

## The trial (2026-12-21), by hand

- Linux: `bazel-disk/` 14 GB removed inside; the volume stayed 39.1 GB on the
  Mac until the one-off `fstrim` (42.9 GiB trimmed): **18.0 GB**.
- Windows: `bazel-disk` 17.8 GB removed; a retrim and a compaction gave about
  5 GB a disk; after a restart ReFS reported 12.8 GB used on `D:` (28.9
  before), and a second retrim and compaction gave **`D:` 35.8 GB, `C:` 46.7
  GB** (from 53.7 and 51.9).
- The Mac: 12.9 GB removed, the cache root 35.5 to **22.5 GB**.
- About 59.6 GB freed in all. `D:` still holds 23 GB more on the Mac than
  ReFS uses inside: untried, whether more rounds give more.

## Consequences

- No rebuild of `main` is expected after it, the output bases being kept; the
  next `just loop` shows it (the plan's Task 6, on Tomas's word).
- Going back to an older branch, or a new worktree, compiles what the disk
  cache would have given: DuckDB included, minutes on the Mac, 6 to 9 in the
  Linux machine, more on Windows.
- The Windows VM is left stopped: the next run starts it, a cold boot of about
  a minute.

## The agent's calls, Tomas's to overrule

- The name `just clean merged`, not the plan's `just clean local merged`, for
  the reason above.
- The Windows restart is a shut-down and a start, both waited for, not
  `prlctl restart`, so no ssh answer comes from before the reboot.
- On the Mac a refusal stops the whole clean; a machine that fails does not
  stop the next, and the exit is 1 naming it.
