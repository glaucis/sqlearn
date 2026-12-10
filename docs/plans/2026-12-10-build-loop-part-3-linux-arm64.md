---
type: plan
tags: [build-loop, linux, arm64, vm, apple-container, bazel]
summary: "Part 3 of the build loop: Linux arm64 on the Mac, in Apple's container (Lima if it stumbles), Ubuntu 24.04 pinned, driven by just linux-vm, so the C++, module, SQL and library tests run on Linux before a push."
related: [docs/plans/2026-12-10-build-loop.md, docs/specs/build-loop.md, docs/architecture/stores.md, docs/architecture/setup.md, docs/adr/0083-linux-and-windows-on-github-alone.md]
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
(`tools/.pixi`, `tools/.pixi-bin`, `tools/bin`, `.venv`, `build/`), and its
caches in `/opt/sqlearn_cache`, a volume. A new `<where>` of `just`,
`linux-vm`, starts the machine, runs the same `just <task> local <types>` in
it, and stops it, under a lock so one VM loop runs at a time. Task 2's probe
proves this layout before any of it is built.

**Tech Stack:** Apple `container` (CLI `container`, macOS 26 or later; this Mac
runs macOS 27.2.1, 16 GB, 8 cores), Ubuntu 24.04 arm64, Bazel 9.3.3 and the
locked tools as on GitHub's `linux-arm64` place, bash and Python 3.12 under
uv for the driver, pytest with a stand-in `container` for its tests.

**Spec:** [the build loop and its caches](../specs/build-loop.md): "Linux arm64
is built and tested on the Mac too", "Each machine keeps its own caches", "The
agent's calls" (the Linux VM follows GitHub's Linux; the cache folder's path;
the VMs' setup). **Index:** [the index plan](2026-12-10-build-loop.md), part 3.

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
- The machine's caches on its own disk, `/opt/sqlearn_cache`, the Mac's
  layout (`bazel/`, `bazel-disk/`, `bazel-repo/`, `uv/`, `pixi/`); never on
  the shared folder. Each on `docs/architecture/stores.md` with its owner,
  bound and cleaner (ADR 0082) in the commit that makes it.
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

- [ ] **Step 1: Ask Tomas**, with sizes found on the release page and the
  image's manifest: install `container` (the signed package from
  `github.com/apple/container/releases`, a double click and his administrator
  password); `container system start --enable-kernel-install` (downloads the
  default kernel); `container image pull` of Ubuntu 24.04 arm64 by the digest
  `bazel.yml`'s `ubuntu-24.04-arm` runner image matches. Each is his to run
  or approve; the agent runs only what he says.
- [ ] **Step 2: Record** each version and digest in the section, and the
  commands, as he ran them.
- [ ] **Step 3: Commit**: `docs: the Linux machine's installs`.

### Task 2: The probe

**Files:**
- Create: nothing kept but the findings; scratch scripts live in the
  scratchpad.
- Modify: `docs/plans/2026-12-10-build-loop.md` ("Measured", part 3), this
  plan's tasks 3 to 6 if an answer changes them

- [ ] **Step 1: Answer questions 1 to 4** with a throwaway machine (8 GB, 6
  cores, the checkout bind-mounted at its own path, volumes over the five
  folders and at `/opt/sqlearn_cache`), `bash tools/fetch.sh` in it, then
  `just test local engine`. Each answer with the command that showed it.
- [ ] **Step 2: Time question 5**, the load recorded (index plan's standing
  go-ahead): cold, then incremental; the shared folder's read speed.
- [ ] **Step 3: Question 6**, the memory before, during and after.
- [ ] **Step 4: Decide** `container` or Lima by the spec's rule (Lima if
  `container` stumbles: an answer it cannot give, or an incremental build
  more than twice GitHub's `linux-arm64` by change); write the answers and
  the decision under "Measured"; rewrite tasks 3 to 6 if needed.
- [ ] **Step 5: Remove the throwaway machine and its volumes**; commit the
  docs: `docs: the Linux machine's probe`.

### Task 3: The machine's definition

**Files:**
- Create: `tools/linux-vm/Containerfile` (from the pinned digest; git, curl,
  ca-certificates and what the probe showed missing, from Ubuntu's snapshot
  service at a pinned date; a user `sqlearn` of uid 501),
  `tools/linux-vm/image.txt` (the digest and the snapshot date)
- Create: `validation/_linux_vm.py` (`machine_spec(root: Path) ->
  MachineSpec`: the name `sqlearn-linux`, cpus 6, memory `8g`, the bind
  mount, the overlay volumes and the cache volume, each by its mount target)
- Test: `tests/validation/test__linux_vm.py`

**Interfaces:**
- Produces: `MachineSpec` (a frozen dataclass: `name: str`, `cpus: int`,
  `memory: str`, `mounts: tuple[Mount, ...]`), `Mount(kind: Literal["bind",
  "volume"], source: str, target: str)`; `create_args(spec) -> list[str]`,
  the `container run -d --name ... --init ...` arguments.

- [ ] **Step 1: Write the failing tests**:
      `test_the_machine_mounts_the_checkout_at_its_own_path`,
      `test_the_platform_folders_lie_on_volumes` (the five overlays and
      `/opt/sqlearn_cache`), `test_the_machine_has_8g_and_6_cores`,
      `test_the_image_is_pinned_by_digest` (`image.txt` holds a `sha256:` digest
      and a snapshot date; `bazel.yml`'s Ubuntu runner is named beside it).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Write the definition**, from task 2's answers.
- [ ] **Step 4: Build the image once** (a download: on Tomas's word, asked
  with its size); run the tests.
- [ ] **Step 5: Commit**: `feat: the Linux machine's definition`.

### Task 4: The machine's own Bazel settings

**Files:**
- Modify: as task 2's answer to question 4 decides (`tools/bazel_cache_rc.sh`,
  the wrapper in `tools/fetch.sh`, `.bazelrc`); test in
  `tests/checks/test_bazel_wrapper.py`

**Interfaces:**
- Produces: in the machine, Bazel's three stores under `/opt/sqlearn_cache`
  and no convenience link in the checkout; on the Mac, nothing changed.

- [ ] **Step 1: Write the failing tests**:
  `test_the_machine_writes_nothing_the_mac_reads` (with `SQ_CACHE` another
  root and the machine's flag set, the wrapper leaves the checkout's
  `.bazelrc.cache` and the Mac's settings byte for byte), and one for the
  convenience links.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** the answer.
- [ ] **Step 4: Run** the tests, `just check local all`, `just verify local`.
- [ ] **Step 5: Commit**: `feat: the Linux machine's Bazel settings`.

### Task 5: `just <task> linux-vm <types>`

**Files:**
- Modify: `validation/_linux_vm.py` (`run(root, task, types, depth) -> int`:
  start or create the machine, `container exec` as `sqlearn` with the
  checkout's path as the working folder, `just <task> local <types>
  [depth]`, stop it, return the exit code), `validation/_command.py` and the
  justfile's `<where>` parsing (the new `linux-vm`), `just/*.just` where a
  task lists its places
- Test: `tests/validation/test__linux_vm.py`,
  `tests/validation/test__command.py`

**Interfaces:**
- Consumes: `MachineSpec`, `create_args` (task 3).
- Produces: `just test linux-vm engine python sql` and the same grammar for
  `check`, `build`, `validate`; a lock file in the cache root,
  `.linux-vm.lock`, held for the run.

- [ ] **Step 1: Write the failing tests**, with a stand-in `container` on
  PATH that records its calls: `test_linux_vm_runs_the_same_command_inside`,
  `test_the_machine_is_stopped_after`,
  `test_a_failure_in_the_machine_stops_it_and_fails`,
  `test_linux_vm_without_container_refuses` (and with its service down),
  `test_a_second_run_waits`, `test_a_worktree_is_mounted_with_its_git`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement**; `just --list` and the justfile's comment name
  the new place.
- [ ] **Step 4: Run** the tests, `just check local all`, `just verify local`.
- [ ] **Step 5: Commit**: `feat: just runs in the Linux machine`.

### Task 6: The stores, the clean, and the ADR

**Files:**
- Create: `docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md`
  (amends 0083), listed in `docs/adr/index.md`
- Modify: `docs/architecture/stores.md` (the machine's volumes, the image,
  `container`'s own data folder: where, owner, bound, cleaner),
  `validation/_linux_vm.py` (the daily clean of part 1 runs in the machine
  too, against its own root; the volumes' size bound at creation)
- Test: `tests/validation/test__linux_vm.py`

- [ ] **Step 1: Write the failing test**
  `test_the_cache_volume_is_bounded` (its creation names a size within the
  spec's 60 GB) and `test_the_machine_cleans_its_own_root` (the run inside
  passes its own `SQ_CACHE`, so part 1's daily clean takes it).
- [ ] **Step 2: Run them and see them fail; implement; see them pass.**
- [ ] **Step 3: Write the ADR and the stores page's rows.**
- [ ] **Step 4: Commit**: `feat: the Linux machine's stores and its ADR`.

### Task 7: Measured, and the docs

**Files:**
- Modify: `docs/architecture/setup.md`, `docs/architecture/testing.md` (the
  new place), `docs/plans/2026-12-10-build-loop.md` (part 3's row and
  "Measured"), `HANDOFF.md`, `CLAUDE.md` (its rule from ADR 0083: "The Mac
  builds and tests macOS only" becomes the new ADR's)

- [ ] **Step 1: The pass mark**: `just test linux-vm engine python sql`
  passes on the tree; its time cold (the machine new) and warm, the load
  recorded.
- [ ] **Step 2: An incremental rebuild**: one line of
  `engine/src/core/error.cpp` changed, `just test linux-vm engine` timed,
  then undone.
- [ ] **Step 3: The memory**: what the machine held, and after it stopped
  (the pass mark: its memory back).
- [ ] **Step 4: The docs** as listed; `just fmt local all`,
  `just check local all`, `just verify local`.
- [ ] **Step 5: Commit**: `docs: the Linux machine measured`, the index
  plan's part 3 row ticked in it.
