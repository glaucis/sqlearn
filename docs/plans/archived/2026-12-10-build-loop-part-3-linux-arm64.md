---
type: task
tags: [linux, arm64, container, vm, build-loop, bazel, just, caching]
summary: "Archived implementation plan (part 3 of the build loop) for building and testing Linux arm64 on the Mac in an Apple `container` VM with its own caches, driven by `just <task> linux-vm`, broken into seven tasks."
related: [docs/architecture/stores.md, docs/architecture/setup.md, docs/architecture/testing.md, docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/build-loop.md, tools/linux-vm/Containerfile, tools/linux-vm/image.txt, validation/_linux_vm.py, validation/_command.py, tests/validation/test__linux_vm.py, tests/validation/test__command.py, tests/checks/test_tools_fetch.py]
mdindex: [type=0ebb42, tags=2d274b, summary=473674, related=feb7b0, qmd=fa379f]
qmd: {metadata: {type: task, tags: [linux, arm64, container, vm, build-loop, bazel, just, caching], archived: true}}
---

# Part 3: Linux arm64 on the Mac, implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** `just test linux-vm engine python sql` builds and tests the checkout
in a Linux arm64 machine on this Mac, natively, with its own caches, and stops
the machine after, so a Linux failure shows in minutes instead of a GitHub run.

**Architecture:** one long-lived machine of Apple's `container` (a container run
as a lightweight VM, Apache-2.0), from Ubuntu 24.04 arm64 pinned by digest, 8 GB
and 6 cores. It sees the checkout at the same path as the Mac, bind-mounted
from the home folder, so nothing is copied; what must differ by platform lies
on volumes of the machine's own disk, mounted over the checkout's paths
(`tools/.pixi`, `tools/.pixi-bin`, `.venv`, `build/`; `tools/bin` stays shared,
as task 4 built it), and its caches on a volume mounted at the Mac's cache root
path, so the Bazel wrapper finds the same root (as built, after task 2's
probe). A new `<where>` of `just`,
`linux-vm`, starts the machine, runs the same `just <task> local <types>` in
it, and stops it, under a lock so one VM loop runs at a time. Task 2's probe
proves this layout before any of it is built.

**Tech Stack:** Apple `container` (CLI `container`, macOS 26 or later; this Mac
runs macOS 27.2.1, 16 GB, 8 cores), Ubuntu 24.04 arm64, Bazel 9.3.3 and the
locked tools as on GitHub's `linux-arm64` place, bash and Python 3.12 under
uv for the driver, pytest with a stand-in `container` for its tests.

**Spec:** [the build loop and its caches](../../specs/archived/build-loop.md):
"Linux arm64 is built and tested on the Mac too", "Each machine keeps its own
caches", "The agent's calls" (the Linux VM follows GitHub's Linux; the cache
folder's path; the VMs' setup). **Index:**
[the index plan](2026-12-10-build-loop.md), part 3.

## Global constraints

The index plan's, and these from the spec:

- Every download is on Tomas's word first, asked when reached, with its size:
  `container`'s installer, its kernel, the Ubuntu image, the packages the image
  adds, and Lima if it comes to that.
- The machine: Ubuntu 24.04 LTS arm64, its image pinned by digest in the
  repository, moved in the same commit as `bazel.yml`'s Ubuntu runners; 8 GB
  and 6 cores; one VM loop at a time.
- Compiled natively in the machine, never cross-compiled; the compiler,
  libstdc++, Python and Bazel from the locks, as on GitHub's `linux-arm64`.
- The machine's caches on its own disk, the volume `sqlearn-linux-cache` mounted
  at the Mac's cache root path (as built, after task 2's probe), the Mac's
  layout (`bazel/`, `bazel-disk/`, `bazel-repo/`, `uv/`, `pixi/`); never on the
  shared folder. Each on `docs/architecture/stores.md` with its owner, bound and
  cleaner (ADR 0082) in the commit that makes it.
- Nothing the machine writes may change what the Mac's own commands see: no
  file of the checkout rewritten for Linux, no Mac Bazel server restarted.
- Linux x64 and Windows stay on GitHub; this part touches no workflow but
  for the image's pin beside the runners.
- A new ADR amends ADR 0083 ("the Mac builds and tests macOS only") when the
  machine is built (task 6).

## The questions task 2 settles

The design above rests on these; each is answered by the probe, measured, and
written under "Measured" in the index plan before tasks 3 to 6 run. If an
answer breaks the design, the controller rewrites tasks 3 to 6 from it before
dispatching them; a change from `container` to Lima stays within the spec, a
change from the shared checkout to a copy is brought to Tomas.

1. Does a named volume mount over a folder inside a bind mount (the overlays)?
2. Who owns the shared files in the machine, and can a user of uid 501 build
   in it (git's `safe.directory`, Bazel refusing root's sandbox)?
3. Does Bazel's `linux-sandbox` work (user namespaces in `container`'s
   kernel), as `//engine/bazel/tests:sandbox_test` holds on GitHub?
4. How does the machine get its own Bazel settings (`.bazelrc.cache` is
   written into the shared checkout with the Mac's paths, part 1): a startup
   `--bazelrc` the wrapper passes, the home `.bazelrc` (as Windows' runners
   do), or another way; and the convenience links (`bazel-bin`, `bazel-out`)
   kept out of the shared checkout.
5. How long: a cold `just test local engine` in the machine, then the same
   after one changed line of `engine/src/core/error.cpp`; the read speed of
   the shared folder against the machine's own disk.
6. Memory: what the machine holds while it runs and after `container stop`
   (Activity Monitor's or `vm_stat`'s numbers).

## Review focus

The inputs the spec implies and no task below would otherwise meet, most
likely first; each has its test in the task named:

1. The Mac's own `just` run while the machine is up, or after it ran: no file
   of the checkout changed, no Mac Bazel restart (task 4,
   `test_the_machine_writes_nothing_the_mac_reads`).
2. `container` not installed, or its service not started: refused with a
   `Fix:` line naming the step, never a traceback (task 5,
   `test_linux_vm_without_container_refuses`).
3. A second `just ... linux-vm` while one runs: it waits on the lock, says so,
   and never starts a second machine (task 5, `test_a_second_run_waits`).
4. A failure in the machine: its exit code and its closing table reach the
   Mac's terminal, and the machine is stopped all the same (task 5,
   `test_a_failure_in_the_machine_stops_it_and_fails`).
5. A worktree: the machine sees the worktree's path and the main checkout's
   `.git` it names (task 5, `test_a_worktree_is_mounted_with_its_git`).

---

### Task 1: The installs, on Tomas's word

**Files:**
- Modify: `docs/architecture/setup.md` (a section "The Linux machine": the
  steps, each a command or a click)

- [x] **Step 1: Ask Tomas**, with sizes found on the release page and the
  image's manifest: install `container` (the signed package from
  `github.com/apple/container/releases`, a double click and his administrator
  password); `container system start --enable-kernel-install` (downloads the
  default kernel); `container image pull` of Ubuntu 24.04 arm64 by the digest
  `bazel.yml`'s `ubuntu-24.04-arm` runner image matches. Each is his to run
  or approve; the agent runs only what he says.
- [x] **Step 2: Record** each version and digest in the section, and the
  commands, as he ran them.
- [x] **Step 3: Commit**: `docs: the Linux machine's installs`.

### Task 2: The probe

**Files:**
- Create: nothing kept but the findings; scratch scripts live in the
  scratchpad.
- Modify: `docs/plans/archived/2026-12-10-build-loop.md` ("Measured", part 3),
  this plan's tasks 3 to 6 if an answer changes them

- [x] **Step 1: Answer questions 1 to 4** with a throwaway machine (8 GB, 6
  cores, the checkout bind-mounted at its own path, volumes over the five
  folders and at `/opt/sqlearn_cache`), `bash tools/fetch.sh` in it, then
  `just test local engine`. Each answer with the command that showed it.
- [x] **Step 2: Time question 5**, the load recorded (index plan's standing
  go-ahead): cold, then incremental; the shared folder's read speed.
- [x] **Step 3: Question 6**, the memory before, during and after.
- [x] **Step 4: Decide** `container` or Lima by the spec's rule (Lima if
  `container` stumbles: an answer it cannot give, or an incremental build
  more than twice GitHub's `linux-arm64` by change); write the answers and
  the decision under "Measured"; rewrite tasks 3 to 6 if needed.
- [x] **Step 5: Remove the throwaway machine and its volumes**; commit the
  docs: `docs: the Linux machine's probe`.

### Task 3: The machine's definition

Rewritten after task 2's probe (2026-12-10): four overlays, not five
(`tools/bin` is the Mac's, shared: identical by construction, and a volume
cannot be moved by `fetch.sh`); the sandbox's flags; the image's own tools; uid
501 throughout.

**Files:**
- Create: `tools/linux-vm/Containerfile` (from the pinned digest; git, curl,
  ca-certificates, `python3` and what the probe found missing, from Ubuntu's
  snapshot service at a pinned date; uv and just at the versions GitHub's places
  set up (`bazel.yml`'s `uv-version`, the prepare action's `just-version`;
  `tools/expected.toml` names neither), from their GitHub releases, checksums
  verified; a user `sqlearn` of uid 501; `safe.directory '*'` in
  `/etc/gitconfig` (fix round 1: every worktree trusted); `~/.bazelrc` of that
  user holding `common --experimental_convenience_symlinks=ignore`),
  `tools/linux-vm/image.txt` (the base digest, the snapshot date, the runner,
  and uv's and just's versions with their SHA-256)
- Create: `validation/_linux_vm.py` (`machine_spec(root: Path) -> MachineSpec`:
  the name `sqlearn-linux`, cpus 6, memory `8g`, the bind mount of the
  checkout at its own path (for a worktree, the main checkout's folder too,
  which holds the `.git` it names), the four overlay volumes (`tools/.pixi`,
  `tools/.pixi-bin`, `.venv`, `build`), the cache volume mounted at the Mac's
  cache root path, so the wrapper finds the same root and writes nothing)
- Test: `tests/validation/test__linux_vm.py`

**Interfaces:**
- Produces: `MachineSpec` (a frozen dataclass: `name: str`, `cpus: int`,
  `memory: str`, `mounts: tuple[Mount, ...]`), `Mount(kind: Literal["bind",
  "volume"], source: str, target: str)`; `create_args(spec) -> list[str]`,
  the `container run -d --init --name ... --cpus 6 --memory 8g --masked-path
  NONE --read-only-path NONE ...` arguments; `volume_args(spec) ->
  list[list[str]]`, each volume's `container volume create -s <size>`.

- [x] **Step 1: Write the failing tests**:
  `test_the_machine_mounts_the_checkout_at_its_own_path`,
  `test_the_platform_folders_lie_on_volumes` (the four overlays; `tools/bin`
  not among them), `test_the_cache_volume_sits_at_the_macs_root_path`,
  `test_the_machine_has_8g_and_6_cores`,
  `test_the_sandbox_can_mount_proc` (the two `NONE` flags),
  `test_the_image_is_pinned_by_digest` (`image.txt` holds a `sha256:` digest
  and a snapshot date; `bazel.yml`'s Ubuntu runner is named beside it).
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Write the definition.**
- [x] **Step 4: Build the image once** (its packages and uv's and just's
  binaries are downloads under the ledger's ruling); in it, the volumes
  chowned to 501 and their `lost+found` removed by a first-start step; run
  the tests.
- [x] **Step 5: Commit**: `feat: the Linux machine's definition`.

### Task 4: fetch.sh in the machine leaves the Mac's tools alone

The probe found the wrapper needs no change: with the cache volume at the Mac's
root path and `SQ_CACHE` passed through only when the Mac sets it, the machine
writes the same `.bazelrc.cache` bytes, so nothing changes. What does need
changing: `tools/fetch.sh`'s work folder and lock lie in the shared `tools/`,
its last step moves a new `bin/` over the shared one, and `deep` would move the
1.8 GB environment into the shared folder.

**Files:**
- Modify: `tools/fetch.sh`; test in `tests/checks/test_tools_fetch.py`

**Interfaces:**
- Produces: `fetch.sh` leaves `bin/` as it is when what it would place is
  identical (names, link targets, the wrapper's bytes); its work folder and
  lock lie inside `tools/.pixi-bin/` (a volume in the machine, a folder on the
  Mac); `deep` is refused, with a `Fix:` line, where `tools/.pixi` is a mount
  point (`mountpoint -q` or comparing `stat -c %d` with its parent).

- [x] **Step 1: Write the failing tests**:
  `test_fetch_leaves_an_identical_bin_alone` (its inode and mtime kept),
  `test_fetch_works_inside_pixi_bin` (no work folder or lock left in `tools/`
  during or after), `test_deep_is_refused_on_a_mounted_environment`.
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** the tests, `bash tools/fetch.sh` on the Mac (nothing
  changes: `ls -li tools/bin` before and after), `just check local all`,
  `just verify local`.
- [x] **Step 5: Commit**: `feat: fetch.sh leaves a shared tools/bin alone`.

### Task 5: `just <task> linux-vm <types>`

**Files:**
- Modify: `validation/_linux_vm.py` (`run(root, task, types, depth) -> int`:
  create the volumes and the machine if missing, start it if stopped, run
  `bash tools/fetch.sh` in it before every command (as built after the final
  review: a second when nothing changed, the lock's tools after a change),
  then `container exec --user 501 --workdir <checkout> sqlearn-linux
  just <task> local <types> [depth]` with `SQ_CACHE` passed only when the Mac
  set it, stop it, return the exit code), `validation/_command.py` and the
  justfile's `<where>` parsing (the new `linux-vm`), `just/*.just` where a
  task lists its places
- Test: `tests/validation/test__linux_vm.py`,
  `tests/validation/test__command.py`

**Interfaces:**
- Consumes: `MachineSpec`, `create_args`, `volume_args` (task 3).
- Produces: `just test linux-vm engine python sql` and the same grammar for
  `check`, `build`, `validate`; a lock file held for the run,
  `~/Library/Caches/sqlearn-linux.lock` as built (one machine for every checkout
  and cache root, so not in a cache root). Every command in the machine runs as
  uid 501, never root (the probe: a root lookup on the shared folder flips its
  owners for a second and breaks git).

- [x] **Step 1: Write the failing tests**, with a stand-in `container` on
  PATH that records its calls: `test_linux_vm_runs_the_same_command_inside`,
  `test_every_command_in_the_machine_runs_as_501`,
  `test_the_machine_is_stopped_after`,
  `test_a_failure_in_the_machine_stops_it_and_fails`,
  `test_linux_vm_without_container_refuses` (and with its service down),
  `test_a_second_run_waits`, `test_a_worktree_is_mounted_with_its_git`.
- [x] **Step 2: Run them and see them fail.**
- [x] **Step 3: Implement**; `just --list` and the justfile's comment name
  the new place.
- [x] **Step 4: Run** the tests, `just check local all`, `just verify local`.
- [x] **Step 5: Commit**: `feat: just runs in the Linux machine`.

### Task 6: The stores, the clean, and the ADR

**Files:**
- Create: `docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md`
  (amends 0083; says why the machine runs with `--masked-path NONE
  --read-only-path NONE`: Bazel's sandbox mounts `/proc`), listed in
  `docs/adr/index.md`
- Modify: `docs/architecture/stores.md` (the five volumes, sparse ext4 images
  in `~/Library/Application Support/com.apple.container/volumes/`; the image;
  `container`'s own data folder and kernel; the machine's root file system,
  kept across stops, holding uv's Python, 90 MB: where, owner, bound,
  cleaner), `validation/_linux_vm.py` (each volume's size bound at creation;
  `UV_PYTHON_INSTALL_DIR` under the cache root, so uv's Python lies on a
  bounded volume)
- Test: `tests/validation/test__linux_vm.py`

- [x] **Step 1: Write the failing tests**
  `test_each_volume_is_bounded` (the cache volume within the spec's 60 GB,
  the others sized to what the probe measured, with room),
  `test_the_machine_cleans_its_own_root` (the run inside reaches part 1's
  daily clean against the volume's root), and
  `test_uvs_python_lies_on_the_cache_volume`.
- [x] **Step 2: Run them and see them fail; implement; see them pass.**
- [x] **Step 3: Write the ADR and the stores page's rows.**
- [x] **Step 4: Commit**: `feat: the Linux machine's stores and its ADR`.

### Task 7: Measured, and the docs

**Files:**
- Modify: `docs/architecture/setup.md`, `docs/architecture/testing.md` (the
  new place), `docs/plans/archived/2026-12-10-build-loop.md` (part 3's row and
  "Measured"), `HANDOFF.md`, `CLAUDE.md` (its rule from ADR 0083: "The Mac
  builds and tests macOS only" becomes the new ADR's)

- [x] **Step 1: The pass mark**: `just test linux-vm engine python sql`
  passes on the tree; its time cold (the machine new) and warm, the load
  recorded. Passed on the image with `unzip` and `build-essential`: 27 s, 19 s
  warm; the first cold run (541 s) had failed for want of them (the index
  plan, "Measured").
- [x] **Step 2: An incremental rebuild**: one line of
  `engine/src/core/error.cpp` changed, `just test linux-vm engine` timed,
  then undone.
- [x] **Step 3: The memory**: what the machine held, and after it stopped
  (the pass mark: its memory back).
- [x] **Step 4: The docs** as listed; `just fmt local all`,
  `just check local all`, `just verify local`.
- [x] **Step 5: Commit**: `docs: the Linux machine measured`, the index
  plan's part 3 row ticked in it.
