---
type: adr
tags: [windows, arm64, parallels, build-loop, ssh, caching, ci]
summary: "Decision to also build and test Windows arm64 on the Mac in a Parallels VM driven over SSH, with rulings on code transfer, disks, locking, cleaning and the gaps kept versus GitHub CI."
related: [docs/adr/0083-linux-and-windows-on-github-alone.md, docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-11-build-loop-part-4-windows-arm64.md, docs/architecture/setup.md, docs/architecture/stores.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, validation/_windows_vm.py, validation/_stores.py, engine/bazel/windows_runner.bazelrc, engine/bazel/skipped_on_windows.txt, tools/fetch.sh]
mdindex: [type=0fc814, tags=6e253b, summary=c8d8f2, related=13b22f, qmd=8037aa]
qmd: {metadata: {type: adr, tags: [windows, arm64, parallels, build-loop, ssh, caching, ci], archived: false}}
---
# 0092: Windows arm64 is built on the Mac too

Status: accepted (2026-12-11). Amends
[ADR 0083](0083-linux-and-windows-on-github-alone.md), as
[ADR 0091](0091-linux-arm64-is-built-on-the-mac-too.md) did for Linux. Decided
by Tomas on 2026-12-10 ("Yes, all three": the build loop's parts, Windows arm64
in Parallels among them); the design is
[the build loop's spec](../specs/archived/build-loop.md), part 4, and
[part 4's plan](../plans/archived/2026-12-11-build-loop-part-4-windows-arm64.md).
SSH over `prlctl exec` is the controller's ruling on Tomas's question; the other
rulings below are the agent's and the controller's, for his review.

## Context

ADR 0083 had Windows built and tested on GitHub's runners alone, and a round
of Windows work was a push and a wait for GitHub's `windows-arm64` (DuckDB's
step alone 7 minutes cold there). The Mac is arm64 and runs Parallels Desktop
27.1 with a Windows 11 26H2 arm64 VM, "Windows 11", so Windows arm64 runs on it
natively. Part 3 had just brought Linux arm64 onto the Mac (ADR 0091); Windows
was the next loop.

## Decision

- **Windows arm64 is also built and tested on the Mac**, in the Parallels VM
  "Windows 11", driven by `just test windows-vm ...` (and `check`, `validate`,
  `build`), `validation/_windows_vm.py`. It stands for GitHub's
  `windows-arm64` place; GitHub stays where Windows is proved, and Windows
  x64 stays on GitHub alone. The rest of ADR 0083 holds. It runs
  `just <task> local <types>` in the machine, so it selects the tests as `just`
  does on the Mac, not as `bazel.yml` does on Windows: it leaves out the `full`
  and `push` tags, not `check`, and passes no `--config=ci`, where `bazel.yml`
  filters `-full,-check`. So `pins_test` (tagged `push`) runs on GitHub alone,
  and `just check windows-vm` asks for the checks GitHub's Windows run filters
  out, which are incompatible on Windows (`sq_check_compatibility`) and skip;
  no wheel is built there, as on GitHub's Windows places.
- **The machine**: 6 cores and 8 GB, Visual Studio Build Tools 2026 with the
  arm64 MSVC and the Windows SDK 10.0.26100, Git for Windows (its bash is
  Bazel's shell, as on GitHub), uv and just at the versions GitHub's places
  set up; Bazel and the locked tools by `tools/fetch.sh` in it, every run.
  Its set-up, each download with its size and checksum, is in
  [setup](../architecture/setup.md), "The Windows machine".
- **Its own disks**: a clone at `D:\src\sqlearn` and the caches at
  `D:\sqlearn_cache`, both on a Dev Drive (ReFS, 128 GB, its own virtual disk),
  Bazel's output root at `D:/sqb`. No folder of the Mac is shared for our
  commands: Bazel does not work on a shared folder (slow, and no junctions).
- **One machine at a time**: a run takes the Linux machine's lock, stops the
  Linux machine if it runs, resumes Windows (or starts it when stopped), and
  suspends it after whatever happened, Ctrl-C and SIGTERM included. It holds
  in one direction only: a Linux run (`_linux_vm.run`) takes the same lock,
  so two runs never overlap, but it does not suspend a Windows machine left
  running (one found running before a Windows run is left so).
- **Every store has an owner, a bound and a cleaner**,
  [on the stores page](../architecture/stores.md), "The Windows machine"
  ([ADR 0082](0082-every-store-has-an-owner-and-a-cleaner.md)): the cache root
  inside it is held to the Mac's bounds by the daily clean that ends each
  `just` command there, Bazel's output root on `D:/sqb` judged with it; `just
  clean windows-vm` runs that clean now; and the Mac's daily clean compacts its
  disk images once a week, when the machine is stopped.

## The rulings

Each with its reason, and what it costs if it is wrong.

- **SSH drives Windows, not `prlctl exec`** (Tomas's question, the controller's
  ruling of 2026-12-11). It saves no memory and no build time, but it brings
  the remote command's exit code and its output streamed as it comes, runs as
  the user `tomas` in his own environment (`prlctl exec` runs as SYSTEM, since
  nobody signs in after a boot), and needs no shared folder. Windows' own
  OpenSSH server listens on Parallels' shared subnet alone, key only. If wrong:
  a run is slower to start than `prlctl exec` by the SSH handshake, and the
  machine runs a server the Mac's commands depend on.
- **The code crosses by `git push` into `refs/sqlearn/run`**, a commit of the
  Mac's working tree made through a temporary index (the Mac's index, stash
  and refs untouched), then a forced checkout in the clone. **The push skips
  the pre-push hook (`--no-verify`)**: that hook guards pushes to GitHub
  (`pins_test`), and refuses exactly the uncommitted state a run carries, such
  as a moved submodule; this push publishes nothing. If wrong: a push to the
  machine is not checked as a push to GitHub would be, which costs nothing as
  long as the machine's clone is never pushed anywhere.
- **The key lives at `~/.config/sqlearn/windows_vm_key`**, with its known hosts
  beside it, because Tomas's settings deny `~/.ssh` to agents. If wrong: one
  more key outside the usual place, which a backup or a rotation of `~/.ssh`
  would miss. The host key is kept and checked under the name
  `sqlearn-windows-vm` (`HostKeyAlias`), not the address Parallels' DHCP gives
  the machine, so a new address is no new host accepted unseen.
- **Parallels' Shared Profile (the Mac's Desktop, Documents and Downloads) and
  its application sharing stay on**, as Tomas had them. Our commands never use
  them. If wrong: Windows can read and write those three folders of the Mac;
  he can turn them off in the VM's Options, Sharing.
- **The machine user's home `.bazelrc` is sqlearn's**: replaced whole at a
  run when its text differs, the runner's file
  (`engine/bazel/windows_runner.bazelrc`) with the output root on `D:/sqb`. If
  wrong: a line Tomas adds there by hand is overwritten by the next run.
- **A run ends any `just.exe` left in the machine before it carries**, and
  `just clean windows-vm` before it trims (a Ctrl-C that ended only the Mac's
  ssh leaves one running). If wrong: it also ends a `just` Tomas started there
  by hand.
- **The machine is left running when it was found running**, and suspended only
  when the run or the clean woke it; a clean puts a machine found stopped back
  to stopped, by a shutdown, never a kill.
- **The daily clean never wakes the machine.** Its caches are trimmed inside it
  only while it is awake: at the end of each `just` command there, and by
  `just clean windows-vm`, which wakes it on purpose. The Mac's daily clean
  only compacts the disk images, with Parallels' `prl_disk_tool compact`,
  never its `--force` (which would drop a suspended machine's state), so only
  when the machine is stopped; a suspended or running one is said once a week,
  with a `Fix:` line. If wrong: a machine always suspended is never compacted
  by the daily clean, and its images keep their largest size until Tomas shuts
  it down and runs `just clean windows-vm` (Parallels also compacts both disks
  while the machine runs, `online-compact=on`, by how much not measured). A
  compaction left to finish (a Ctrl-C, past its hour) outlives the machines'
  lock, so no run, clean or compaction wakes or compacts the machine while
  `ps` shows a `prl_disk_tool compact` of one of its disks: each refuses with
  a `Fix:` line.
- **The gap kept**: the machine does not compare the tests it skipped with
  `engine/bazel/skipped_on_windows.txt`, as `bazel.yml` does; neither do
  `local` and `linux-vm`. A test newly skipped there shows on GitHub alone.
- **Proven by the probe (part 4's task 2, 2026-12-11)**: the remote commands
  under `cmd.exe`, Windows' OpenSSH's default shell (`cd /d`, `set "..."`,
  exit codes and streamed output); the git URL's form,
  `tomas@host:D:/src/sqlearn`, once the push runs its receive-pack through
  Git's bash, since `cmd.exe` keeps the single quotes git puts round the path
  (`b97afdd`); and the wait for SSH, which answers 4.1 s after a resume and
  14.0 s after a cold start, well inside the 60 s. A Ctrl-C on the Mac ends
  `ssh` and leaves the command running in Windows, as the ruling on
  `just.exe` above assumed. The times and the rest: the build loop's index
  plan, "Measured", part 4.

## Consequences

- A round of Windows arm64 work is minutes on the Mac, and a push to GitHub
  proves it.
- The machine adds stores to the Mac: its two disk images (34 GB and 4.7 GB
  on 2026-12-11, after part 4's first runs, bounded at 256 GB and 128 GB) and
  its suspend image (3.1 GB, the machine's memory at most), each a row on the
  stores page with its cleaner.
- Every command in the machine names uv's cache in its cache root
  (`UV_CACHE_DIR`), as `just` does, so a command run outside `just` (the
  trim) keeps it on `D:` too.
- What `bazel.yml` sets from `bazel info` on GitHub's runners
  (`SQ_OUTPUT_BASE`, `SQ_REPOSITORY_CACHE`) the machine sets the same way,
  `just` run under `tools/bazel_info_env.sh` in the same ssh command; the
  Windows probe holds the output base to `SQ_BAZEL_OUTPUT_ROOT`'s root
  (`D:/sqb`) there, and to `C:/sqb` on GitHub, which never sets it.
- Parallels is Tomas's, paid for and installed by him; a release that changes
  `prlctl list -i`'s shape or `prl_disk_tool`'s arguments is met by the tests'
  stand-ins only, not by the real tools, which no test runs.
- `validation/_stores.py` follows a Windows junction where it followed a
  symbolic link (an output base's `install`), so the daily clean keeps an
  install base a running server uses there too.
