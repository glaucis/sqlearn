---
type: guide
tags: [setup, onboarding, bazel, just, git-hooks, tooling, linux-vm, windows-vm]
summary: "Developer guide for setting up a sqlearn clone: locked tools, cache root, Linux and Windows build machines, Bazel, the just recipes, git hooks, editor tools, and where work runs."
related: [docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0085-clang-is-linuxs-only-compiler.md, docs/adr/0091-linux-arm64-is-built-on-the-mac-too.md, docs/adr/0092-windows-arm64-is-built-on-the-mac-too.md, docs/adr/0090-the-build-and-the-checks-move-to-bazel.md, docs/adr/0095-github-runs-bazel-on-each-push.md, docs/architecture/stores.md, docs/architecture/testing.md, docs/architecture/python-versions.md, docs/plans/archived/2026-12-10-build-loop.md, docs/specs/archived/bazel.md, docs/specs/archived/justfile.md]
mdindex: [type=83ca68, tags=a7fed4, summary=7fdd19, related=17849b, qmd=5b8663]
qmd: {metadata: {type: guide, tags: [setup, onboarding, bazel, just, git-hooks, tooling, linux-vm, windows-vm], archived: false}}
---
# Setting up

How to get a working clone, the recipes it gives you, and what the git
hooks do.

## A new laptop

```sh
brew install uv just
just setup
```

`just setup` points git's `core.hooksPath` at `.githooks`, fetches the locked
tools (`bash tools/fetch.sh`, below) and proves them, runs `just doctor`,
fetches the submodules (`git submodule update --init`, then DuckDB inside
duckdb-python: RapidCheck's own submodules stay unfetched), fetches what Bazel
builds with (`tools/bin/bazel fetch //...`, below), runs `uv sync --locked`,
which installs the locked environment into `.venv` on the Python floor, 3.12,
and compiles nothing, and last `just build local module`, which builds the
module by Bazel and puts it into `.venv` (below): the first time it compiles
DuckDB, minutes. Nothing else installs the hooks, so run it once after every
clone. A missing tool is reported and the rest still runs; `just setup` then
exits 1.

After a change to the C++, `just build local module` puts the new module into
`.venv`; until then a `uv run` there imports the old one. The commands of `just`
build what they test themselves, so only work done by hand in `.venv` needs it.

Homebrew gives uv and just alone, which start everything else. The tools are the
repository's, not Homebrew's
([ADR 0084](../adr/0084-the-tools-are-locked-by-pixi.md)): `tools/pixi.lock` and
`tools/checksums.txt` name each with its checksum, and `bash tools/fetch.sh`
puts them in `tools/.pixi`, with links to the chosen ones in `tools/bin`. Every
recipe puts `tools/bin` first on the `PATH` and passes it on as `SQ_TOOLS`, so a
worktree or a copy of the files may use another checkout's. On macOS and Linux
each command first proves that they are the locked ones
(`python -m validation._tools`, a third of a second) and refuses to start when
they are not, with `Fix: bash tools/fetch.sh deep`; a command typed `deep` or
`sweep` hashes every file. Never activate pixi's environment: it would put its
linker before Apple's. On Linux the locked Clang compiles everything too
([ADR 0085](../adr/0085-clang-is-linuxs-only-compiler.md)). Windows keeps its
own tools.

### Moving a tool's version

Each step is one commit's worth, on a branch, and the lock moves for every place
at once:

1. **The manifest.** Write the new version in `tools/pixi.toml` (`==` pins it).
   LLVM is several packages (`clang`, `clangxx`, `clang-tools`, `llvm-tools`,
   `compiler-rt`, `lld`, and per place `libcxx-devel` and `compiler-rt23_*`,
   whose name holds the major version): move them together, and
   `include-what-you-use` with them, since each of its releases is built for one
   Clang.
2. **The lock.** `cd tools && .pixi-bin/pixi lock`, never by hand, and commit
   `tools/pixi.lock` with the manifest. `pixi install --locked` refuses a lock
   that left the manifest.
3. **pixi, gitleaks, Bazel or buildifier themselves.** They are not in the lock:
   each place's line in `tools/checksums.txt` holds the archive's SHA-256 and
   its address, and another line, `<sha256>  <archive>:<program>`, the SHA-256
   of the program inside. Take both from the files you downloaded and read, not
   from the release page alone. Bazel's release binary is its program, with no
   archive: one line a place, its SHA-256 and its address, checked against the
   release's own `.sha256` file and the binary downloaded. buildifier's is the
   same: its release binary of buildtools, one line a place; the literal
   `buildifier version: 10.2.0` of
   `//engine/bazel/toolchain/tests:check_tools_test`
   (`engine/bazel/toolchain/tests/BUILD.bazel`) moves with it.
4. **The links.** In a folder holding copies of `pixi.toml` and `pixi.lock`
   alone, for each of `osx-arm64`, `linux-64` and `linux-aarch64`:
   `PIXI_NO_CONFIG=true <checkout>/tools/.pixi-bin/pixi install --locked
   --platform <place>`, then `PYTHONPATH=<checkout> uv run --no-project python
   -m validation._tools links <place>`. It prints the lines `tools/links.txt`
   must have for that place: the links whose records prove nothing. On
   2026-12-02 the `osx-arm64` run printed this file's 15 lines exactly.
5. **Here.** `bash tools/fetch.sh`, then `just doctor`: the proof names whatever
   does not hold. `tests/checks/test_tools_fetch.py` names the versions the lock
   must hold: move them in the same commit. An LLVM of another minor version
   needs Mull's plugin built for it (`@sq_mull`, its pinned download in
   `engine/bazel/toolchain/mull.bzl`).
6. **Everywhere.** The tools' word moves, so every check runs again here, and
   Linux's on GitHub (`just verify everywhere`, on Tomas's word): Linux and its
   wheel are built by the locked Clang alone.

Xcode is no package: `tools/expected.toml` names the builds accepted on macOS,
as `xcodebuild -version` prints them, and the folder of that build on GitHub's
runner, from the image's Xcode table. Move both lines together; accepting a
build reruns every check, as a lock's move does.

`just doctor` prints that proof, then each tool's version. Apple clang, of an
Xcode whose build `tools/expected.toml` accepts (the proof refuses another, and
the Command Line Tools alone), builds macOS's wheel and the everyday flavours
(`dev`, `debug`, `release`, `profile`, `tsan`); the locked LLVM, in
`tools/.pixi/envs/default`, or where `SQ_LLVM_ROOT` says, runs clang-tidy,
clang-format, clangd, the sanitizers Apple clang lacks, fuzzing, coverage and
Mull. gitleaks is the pre-commit hook's secret check. samply, which
`just profile=yes bench` records with, is optional: it is listed with its
version, or `samply (optional): missing` and `Fix: brew install samply`, and
never changes the exit code.

`uv sync` compiles nothing. It installs sqlearn editable through sqlearn's own
build backend, `engine/backend/sqlearn_backend.py`: a `sqlearn.pth` naming the
checkout's `src/` then `build/module/`, and sqlearn's metadata, its version
setuptools-scm's from git. The module, DuckDB with sqlearn's C++ in one binary,
is Bazel's: `just build local module` builds `//engine/module:site` and copies
its binary, `duckdb/`, `adbc_driver_duckdb/`, `_duckdb-stubs/` and the module's
linker map into `build/module/` (`validation/_module.py`), a file only when its
bytes changed; `just setup` runs it last. A `.venv` whose `build/module/` is
older than the C++ in hand imports the old binary until that command runs again.
uv makes the editable install again when the commit, the tags, `pyproject.toml`
or the backend change (`[tool.uv] cache-keys`), never on the C++. sqlearn builds
in the project's environment (`no-build-isolation-package`), so locking and
syncing read the backend's one requirement, setuptools-scm, from `.venv`,
offline: uv installs the `build` group, exactly `[build-system].requires`,
before it builds sqlearn. Locking reads sqlearn's version from the backend, so
it needs that group installed: `just check local lockfile` and `just upgrade`
run `just _tools-build` first. Before a bare `uv lock` or `uv add` in an empty
environment, run `just _tools-build`. The backend refuses a wheel or an sdist:
the wheel is Bazel's (`just build local package`).

### The cache root

The caches every checkout and worktree of the machine shares are in one folder,
the cache root: `sqlearn_cache`, beside the main checkout (`SQ_CACHE` names
another place, a whole path; `tools/cache_root.sh` finds it and refuses any
other): `bazel/` (an output base each, and the install bases), `bazel-disk/`,
`bazel-repo/`, `uv/` (`UV_CACHE_DIR`) and `pixi/` (DuckDB's two ccaches went
with its CMake step in part 5 of the build loop, removed from a root that still
has them by its daily clean). What is each checkout's own stays in it:
`tools/.pixi/` and `tools/.pixi-bin/`, `.venv/`, `build/`, the linters' caches
and the others of [the stores](stores.md)' Mac table. Each is a row of that
table, with its bound and what cleans it. Every `just` command, even
`just --list`, creates the root if it is missing.

A clean runs at the end of a command once a day (`.trimmed`): it keeps each
bounded folder within its bound (`BOUNDS` in `validation/_stores.py`), removes
an output base whose checkout is gone and an install base of another Bazel
version that no running server uses (an output base's `install` link names it
and the pid in its `server/server.pid.txt` is running) and whose folder was
created over an hour ago, never judged by access or modification times, then
measures the whole root, every folder of it. Past its machine's total (`TOTAL`:
30 GB on the Mac, 25 GB on the Linux machine and the Windows VM; Tomas,
2026-12-15: "make it 30+25+25") it prints a warning in the command's output,
with a `Fix:` line: remove the worktrees you no longer use, whose output bases
the next daily clean then removes, or lower a bound in `BOUNDS`; the clean
checks again in a day. The bounds, one set a machine (`BOUNDS_BY_PLATFORM`), fit
the totals with an output base of 6 to 7 GB; see the stores page.

On GitHub's runners `bazel.yml` and `site.yml` set `SQ_CACHE` to the home's
`.cache/sqlearn`, the folder their Actions cache saves; every other workflow
gets the default root, `sqlearn_cache` beside the checkout in the runner's
workspace.

`tools/bin/bazel` writes `.bazelrc.cache` into the checkout before each
command, which names the root's three Bazel folders; git ignores it, and it is
never edited by hand.

A new worktree gets its tools with `bash tools/fetch.sh`: about 2 seconds, the
tools unpacked from pixi's cache in the root, nothing downloaded. Everything
else it shares: the first `just test local engine` in a worktree measured 37
seconds, with 1,370 disk-cache hits and no compile. The tools stay in each
checkout (`tools/.pixi` is not shared, as the compiler's paths would change);
copying a `tools/.pixi` into a worktree is refused by `just`'s guard: run
`bash tools/fetch.sh` there.

The root is not hidden as `~/.cache` was, so Spotlight indexes it: on 2026-12-10
the load went to 17 to 31 while it indexed about 32 GB. Fix: add the folder to
Spotlight's Privacy list (System Settings, Spotlight, Search Privacy).

### The Linux machine

Linux arm64 is built and tested on this Mac in a machine of Apple's `container`,
a container run as a lightweight VM (part 3 of
[the build loop](../plans/archived/2026-12-10-build-loop.md)). Its installs, as
done on 2026-12-10:

- **`container` 1.7.1**, from Apple's release on GitHub:
  `container-1.7.1-installer-signed.pkg`, 169,630,704 bytes, signed by
  "Developer ID Installer: Apple Inc. - Containerization (UPBK2H6LZM)" and
  notarised, SHA-256
  `b6739caf3d47ca53a78f1a7edf32521420a75c7941838c3cefa75f30b80f5a97`. Tomas
  installed it with his administrator password:
  `sudo installer -pkg container-1.7.1-installer-signed.pkg -target /`. The
  command is `/usr/local/bin/container` (CLI 1.7.1, commit `a15b460`).
- **Its service and kernel**: `container system start --enable-kernel-install`
  (48.9 s) started the service and installed the default kernel: it fetched
  `kata-static-4.3.1-arm64.tar.zst` (676,287,269 bytes) and kept its
  `vmlinux-6.18.56-208-debug` (30.6 MB), in
  `~/Library/Application Support/com.apple.container/kernels/`, linked there as
  `default.kernel-arm64`.
- **The image**: Ubuntu 24.04, pulled by digest for arm64,
  `container image pull --platform linux/arm64 docker.io/library/ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391`
  (4.4 s; 28,964,379 bytes compressed, 96.2 MB unpacked). A run of it reports
  Ubuntu 24.04.5 LTS on kernel 6.18.56 aarch64, with 5 CPUs and 1 GB unless
  `--cpus` and `--memory` say otherwise.

**How to use it.** `just <task> linux-vm <types> [fast | deep | sweep]` runs
`just <task> local <types>` in the machine, on the checkout as it is, pushed or
not, as `just test linux-vm engine python sql`; `check`, `test`, `validate` and
`build` run there
([ADR 0091](../adr/0091-linux-arm64-is-built-on-the-mac-too.md),
`validation/_linux_vm.py`). Each run makes what is missing (the image
`sqlearn-linux:<tag>` from `tools/linux-vm/Containerfile` and its pins in
`tools/linux-vm/image.txt`, the volumes, the machine `sqlearn-linux` with 6
cores and 8 GB), starts the machine, brings its locked tools for linux-aarch64
to the lock (`bash tools/fetch.sh` in it, every run: a second when nothing
changed, and after a change of `tools/pixi.lock` or `tools/checksums.txt` the
only thing that updates them there), runs the command with its output streamed
here, and stops the machine whatever happened. The checkout is shared
at its own path; `tools/.pixi`, `tools/.pixi-bin`, `.venv` and `build` are the
machine's own volumes laid over it, and its caches are a volume mounted at the
Mac's cache root path, so nothing the machine does changes what the Mac's own
commands see. Each volume and its bound is a row of [the stores](stores.md),
"The Linux machine". `container system start` must have run since the Mac
started; without `container` or its service a run is refused with a `Fix:` line.

- **One run at a time.** One machine serves every checkout and worktree; a run
  holds `~/Library/Caches/sqlearn-linux.lock` and a second waits for it. A
  machine made for another checkout, or from an image the pins no longer name,
  is made again, its volumes kept, and the run says which.
- **`build` builds `engine`, `module` and `docs` alone** there: they land in
  Bazel's output or `build/`, the machine's own disks. The other types write
  into the checkout the Mac shares (`dist/`, the site, the stubs, the API's
  list, the results, `compile_commands.json`) and are refused with
  `Fix: just build local <type>`.
- **`dry=yes`** says what would run and calls no `container`:
  `just dry=yes test linux-vm engine`.
- **Exit codes**: the command's own; 2 for a run refused before the machine
  did anything; 125 when the machine was not running when it should have been
  (its failure, not the command's: `container logs sqlearn-linux`, then the
  same command again); 130 for Ctrl-C and 128 and the signal's number for
  SIGTERM and SIGHUP, the machine stopped first. The stop is given 60 s, then
  given up with a `Fix:` line.
- **The first run's cost**, measured 2026-12-11 (the build loop's index plan,
  "Measured"): from no machine, with the image built and the cache volume
  warm from earlier runs, `just test linux-vm engine python sql` took 541 s
  end to end at load 8 to 11: the four volumes made, the locked tools fetched
  for linux-aarch64 (Bazel's Linux binary and pixi's environment), uv's Python
  3.12 (28 MiB), then one Bazel run of 519 s, DuckDB's step built afresh in
  it; that run failed two Python targets for want of `unzip`, `cc` and `cmake`
  in the image. With an empty cache too, the probe's cold `just test local
  engine` alone took 138.6 s. The image, with `unzip` and `build-essential`
  added in a step of its own (`cmake` is the locked tools'), built in 421 s
  over its two cached steps, about 7 minutes of it the snapshot service's 70
  MB at about 100 kB/s. On it the pass mark passed: 27 s, the machine made
  again for the new image, its volumes kept; again warm, 19 s. One changed
  line of `engine/src/core/error.cpp`, then `just test linux-vm engine`: 21 s,
  the machine's start and a new Bazel server in it. The machine holds 2.8 to
  4.4 GB of the Mac's memory while it runs, about 6 GB at the cold build's
  peak, and none once stopped.
- **The system tools GitHub's runner has** and our tests call, beside the
  locked ones: `unzip` (a step of `bazel.yml` reads the wheel with it, run by
  `//tests/checks:test_workflows`) and `cc` from `build-essential`
  (`//tests/engine:test_extension` builds its test extension with it, as a
  user would). They came into the image on 2026-12-11, when the first pass
  mark run found them missing.
- **Slimmed on 2026-12-22** (his "Yes, apply them",
  [the question](../questions/archived/slimming-the-machines.md)): `container`'s
  image builder deleted (2.1 GB; `container build` makes it again for the next
  image build, without its layer cache), and the pixi cache in the cache volume
  emptied (1.8 GB; it grows again only when `tools/pixi.lock` changes).

### The Windows machine

Windows arm64 is built and tested on this Mac in the Parallels VM "Windows 11"
(part 4 of [the build loop](../plans/archived/2026-12-10-build-loop.md)),
reached over SSH. Its set-up, as done on 2026-12-11:

- **The VM**: Parallels 27.1.0, Windows 11 26H2 arm64 (build 10.0.26300.9974),
  6 cores, 8 GB, shared networking at `10.211.55.5` (read with
  `prlctl list -i "Windows 11"`), Parallels Tools installed. Its disks: `hdd0`,
  256 GB expanding, Windows on `C:`; `hdd1`, 128 GB expanding, the Dev Drive
  `D:`. The Windows user is `tomas`, an administrator with a Microsoft account.
  Nobody is signed in after a boot, so `prlctl exec --current-user` fails;
  plain `prlctl exec "Windows 11" ...` runs as SYSTEM and works.
- **Its settings**, on the Mac: the suspended VM resumed and shut down cleanly,
  `prlctl resume "Windows 11"` (2 s) then `prlctl stop "Windows 11"` without
  `--kill` (18 s); then `prlctl set "Windows 11" --cpus 6 --memsize 8192` (from
  4 cores and 6,144 MB) and the second disk:

  ```sh
  prlctl set "Windows 11" --device-add hdd --type expand --size 131072 \
    --iface sata --online-compact on
  ```

  which made `hdd1` at `sata:2`, the image
  `~/Parallels/Windows 11.pvm/harddisk1.hdd` (1 MB on the Mac while empty); then
  `prlctl start "Windows 11"`. At the end `prlctl suspend "Windows 11"`.
- **Sharing**: host shared folders are off, and no folder of the Mac is shared
  for our commands, which use SSH alone. Parallels' Shared Profile (the Mac's
  Desktop, Documents and Downloads) and Shared Applications are on, left as
  Tomas had them (the controller's ruling of 2026-12-11). Our commands never use
  them, but through them Windows can read and write those three folders of the
  Mac. Tomas can turn them off in the VM's Options, Sharing.
- **The key**: `~/.config/sqlearn/windows_vm_key` (ed25519), its public half
  `windows_vm_key.pub` beside it; the VM's host key is kept in
  `~/.config/sqlearn/known_hosts`. Nothing of it is in `~/.ssh`. `just`'s
  commands give ssh `-o HostKeyAlias=sqlearn-windows-vm`
  (`_windows_vm.HOST_KEY_ALIAS`), so the host key is kept and checked under
  that name, whatever address Parallels gives the VM: the first of them
  records it there (`StrictHostKeyChecking=accept-new`), beside the line of
  `10.211.55.5` the proof below left, and a later address is no new host.
- **OpenSSH Server**, as SYSTEM through `prlctl exec` (PowerShell, the script
  passed as `-EncodedCommand`):
  `Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0` (3 min 18 s,
  no restart needed; its install size 17,379,774 bytes; OpenSSH for Windows
  9.5p2, LibreSSL 3.8.2); `sshd` set to Automatic and started; the firewall rule
  `OpenSSH-Server-In-TCP` made again for TCP 22 with
  `-RemoteAddress 10.211.55.0/24`, Parallels' shared subnet alone;
  `PasswordAuthentication no` as the first line of
  `C:\ProgramData\ssh\sshd_config`, and later in the setup the file's head
  made four lines: a comment, `PasswordAuthentication no`,
  `KbdInteractiveAuthentication no` and `PubkeyAuthentication yes`, `sshd -t`
  passing (its default `Match Group administrators`
  block, which reads `administrators_authorized_keys`, kept); the public key
  written to `C:\ProgramData\ssh\administrators_authorized_keys` with
  Microsoft's ACL,
  `icacls <file> /inheritance:r /grant Administrators:F /grant SYSTEM:F`, so
  SYSTEM and Administrators alone; then `Restart-Service sshd`.
- **The proof**:

  ```sh
  ssh -i ~/.config/sqlearn/windows_vm_key \
    -o UserKnownHostsFile=~/.config/sqlearn/known_hosts \
    -o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes \
    tomas@10.211.55.5 whoami
  ```

  answered `tomaspecukeaab0\tomas`, the host key added on that first run. A
  login without the key is refused:
  `Permission denied (publickey,keyboard-interactive)`, seen while
  `PasswordAuthentication no` was the only line set; with
  `KbdInteractiveAuthentication no` too it says
  `Permission denied (publickey)` (checked 2026-12-11).
- **The Dev Drive `D:`**, over SSH (an administrator's session is elevated): the
  disk chosen only if it was the one disk not numbered 0, `RAW`, with no
  partitions, neither boot nor system, and exactly 128 GB (disk 1);
  `Initialize-Disk -Number 1 -PartitionStyle GPT` (Windows adds its 16 MB
  reserved partition). `D:` was the empty Parallels virtual DVD drive, so
  `New-Partition ... -DriveLetter D` was refused ("The requested access path is
  already in use"); the DVD drive was moved to `Z:` (its `Win32_Volume`'s
  `DriveLetter`), then
  `New-Partition -DiskNumber 1 -UseMaximumSize -DriveLetter D` and
  `Format-Volume -DriveLetter D -DevDrive -FileSystem ReFS -NewFileSystemLabel DevDrive`:
  ReFS, 137,371,844,608 bytes. `fsutil devdrv trust D:`;
  `fsutil devdrv query D:` says "a trusted developer volume", Defender's
  `WdFilter` attached. `Set-MpPreference -PerformanceModeStatus Enabled`:
  Defender stays on (real-time protection and antivirus enabled) and scans the
  Dev Drive asynchronously. Long paths: `LongPathsEnabled` = 1 (DWORD) under
  `HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem`.
- **Visual Studio Build Tools 2026**, quiet, from Microsoft's bootstrapper
  `https://aka.ms/vs/18/stable/vs_buildtools.exe` (6,032,448 bytes, its
  Authenticode signature valid, signed by Microsoft Corporation):

  ```powershell
  vs_BuildTools.exe --quiet --wait --norestart --nocache `
    --add Microsoft.VisualStudio.Workload.VCTools `
    --add Microsoft.VisualStudio.Component.VC.Tools.ARM64 `
    --add Microsoft.VisualStudio.Component.Windows11SDK.26100
  ```

  It exited 0 after 7.2 minutes. `vswhere` reports Visual Studio Build Tools
  2026 18.13.0 (18.13.12503.80) in
  `C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools`; MSVC tools
  14.52.37025, with `bin\Hostarm64\arm64\cl.exe` (after `vcvarsall.bat arm64`,
  "Compiler Version 19.52.37032 for ARM64"); the Windows SDK 10.0.26100.0.
  Sizes: the Build Tools folder 4,113 MB, `Windows Kits\10` 1,630 MB, the
  installer 174 MB, the package cache 42 MB (`--nocache`).
- **Git for Windows 2.56.1.windows.2**, from its release on GitHub:
  `Git-2.56.1.2-arm64.exe`, 72,881,112 bytes, SHA-256
  `5ff5bb442ad5cfead030b4a3e490dc7e7d74b83f3a6b1ed85c8e66529c36cbff` (GitHub's
  digest, checked in the VM), signed by Johannes Schindelin; installed with
  `/VERYSILENT /NORESTART /NOCANCEL /SP- /SUPPRESSMSGBOXES /ALLUSERS`, its
  defaults otherwise (Git on the machine's `Path`). `C:\Program Files\Git`
  holds 427 MB.
- **uv 0.13.13** (`f213d1e48`, 2026-12-04), from astral-sh's release on GitHub:
  `uv-aarch64-pc-windows-msvc.zip`, 15,906,291 bytes, SHA-256
  `c01879cbb34ff21add63abe9a3ff44ce164eebf630b559b9a0fc3776604a86b9` (the
  release's `.sha256`); `uv.exe` (31,614,768 bytes), `uvx.exe` and `uvw.exe`
  into `C:\Users\tomas\.local\bin`, where uv's own installer puts them.
- **just 1.59.0**, from casey's release on GitHub:
  `just-1.59.0-aarch64-pc-windows-msvc.zip`, 2,098,112 bytes, SHA-256
  `a72808bc8f8028c25aaae87cf26405d2bd85d2769a779380b344c69607216971` (the
  release's `SHA256SUMS`); `just.exe` (5,016,064 bytes) into the same folder,
  which was added to the user's `Path`. A new SSH session finds `git`, `uv` and
  `just`.
- **Two agents set it up at once**, so some tools were installed twice. The
  first, as SYSTEM through `prlctl exec`, installed Git for Windows
  2.56.1.windows.1 (`Git-2.56.1-arm64.exe`, 64,405,736 bytes) into
  `C:\Program Files\Git`, which the second's 2.56.1.windows.2 then installed
  over; and uv 0.13.13 and just 1.59.0, from the same archives and checksums as
  above, into `C:\Program Files\uv` and `C:\Program Files\just`, both on the
  machine's `Path`, which Windows reads before the user's. Its scripts and
  downloads, about 90 MB, were in `C:\ProgramData\sqlearn-setup\`. Cleaned up on
  2026-12-11, on Tomas's word ("feel free to clean up and set all as you need in
  windows"): `C:\Program Files\uv` and `C:\Program Files\just` were taken off
  the machine's `Path` and deleted, `C:\ProgramData\sqlearn-setup\` deleted (123
  MB in all), and the 1,054 `dd_*.log` files Visual Studio's installer left in
  `%TEMP%` (94 MB) deleted. Now `where uv just` finds only
  `C:\Users\tomas\.local\bin` (uv 0.13.13, just 1.59.0), the machine's `Path`
  ends at `C:\Program Files\Git\cmd`, and one Git for Windows is registered
  (2.56.1.windows.2). The 2026-12-11 check also found about 12 GB of Windows
  Update's Delivery Optimization cache under
  `C:\Windows\ServiceProfiles\NetworkService`, which is Windows' own; on
  2026-12-11 it was cleared with `Delete-DeliveryOptimizationCache -Force` (2.5
  GB freed, `C:` then 155.0 GB free). Git for Windows' arm64 build runs an x64
  MSYS2 `bash.exe` (`x86_64-pc-cygwin`, seen in 2.56.1.windows.1) under
  emulation.

- **Three more, found by the first runs** (2026-12-11, on Tomas's word; part 4's
  probe, the build loop's index plan, "Measured"): Visual Studio's C++ CMake
  tools, for DuckDB's step, which stayed a CMake build that Bazel started until
  part 5 (`setup.exe modify --installPath <BuildTools>`, then
  `--add Microsoft.VisualStudio.Component.VC.CMake.Project` and
  `--quiet --norestart --nocache`, 0.4 minutes, 50 MB: cmake 4.3.1-msvc1, Ninja
  1.13.2); its AddressSanitizer, whose runtime the dev test programs link
  (`--add Microsoft.VisualStudio.Component.VC.ASAN`, the same way, 0.6 minutes,
  999 MB, `clang_rt.asan_static_runtime_thunk-aarch64.lib` in
  `VC\Tools\MSVC\14.52.37025\lib\arm64`); and ccache 4.14.3, the pin of
  `just/tools.just`, from ccache's release on GitHub:
  `ccache-4.14.3-windows-aarch64.zip`, 1,317,256 bytes, SHA-256
  `4c12ee652936c83b7730ff16f93c86e9e905a91aed9549ce1304185f33c8b3e4`, unpacked
  into `C:\Users\tomas\.local\ccache` (3.4 MB), its folder added to the user's
  `Path`. ccache left with DuckDB's step (part 5 of the build loop): on
  2026-12-12, over SSH, its folder (9 files, 3,520,493 bytes) was removed and
  its entry taken out of the user's `Path`, on Tomas's word for the VM's
  clean-ups; the CMake tools stay, used only by `test_extension`, which builds a
  user's extension with Visual Studio's CMake from `@sq_msvc`'s environment. A
  component added after Bazel first fetched `@sq_msvc` is not seen until
  `tools\bin\bazel fetch --config=dev --force --repo=@sq_msvc` runs in the
  clone.
- **The clone**, made by hand once, empty, for the first run's push to fill:
  `mkdir D:\src` and `git init --quiet D:\src\sqlearn`, over SSH. The
  push brings the history; the clone's submodules come from their upstreams.

After task 1's installs `C:` had 170.8 GB free and `D:` 125.8 GB; after the
first runs, 163.4 GB and 122 GB. The VM is left suspended
(`prlctl suspend "Windows 11"`); `prlctl start "Windows 11"` resumes it, and
`sshd` answers without anyone signing in. Windows sometimes resumes with its
network stuck (2026-12-16: the lock screen's clock frozen at the suspend, no
address from Parallels' DHCP, ssh refused; a replug of the adapter did not
help, and the adapter's power management is "Unsupported", so not the
cause): a run that woke it resets it once (`prlctl reset "Windows 11"`) when
ssh does not answer within 60 s, and waits up to 180 s more; a reset brought
ssh back in about 50 s. A VM that was running before the run is never reset.

How it runs (measured 2026-12-11; the index plan, "Measured", part 4):
`just test windows-vm engine python sql` passes (155 passed, 425 skipped as
incompatible, none failed); the first run builds DuckDB there, 29 min 7 s cold;
a warm run of it takes 43 s to 54 s; one changed line of `error.cpp`, 23 s
for `just test windows-vm engine` alone. The VM
resumes in 4.1 s and cold-starts in 14 s; running it holds about 8.4 GB of the
Mac's memory, and suspended none, its suspend image 3.1 GB. How to run it and
clean it: [testing](testing.md), "On the Windows machine".

Slimmed on 2026-12-22 (his "Yes, apply them",
[the question](../questions/archived/slimming-the-machines.md)): 21 Store apps
removed for every user and deprovisioned, Copilot uninstalled, System Protection
off on `C:` with its shadow copies deleted, Delivery Optimization's cache
emptied and its download mode 0 by policy
(`HKLM\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization`), `D:`'s slabs
consolidated; with a restart, a retrim and a compaction, `C:` 44.4 to 40.3 GB
and `D:` 35.8 to 17.5 GB on the Mac. Each is undone by reinstalling from the
Store, turning System Protection on, or deleting the policy value.

Its caches are trimmed inside it at the end of each `just` command there;
`just clean windows-vm` trims them now and, when the machine was stopped,
compacts its disk images on the Mac, which the Mac's daily clean also does once
a week for a stopped machine. Each store, its bound and its cleaner:
[the stores](stores.md), "The Windows machine"
([ADR 0092](../adr/0092-windows-arm64-is-built-on-the-mac-too.md)).

### Bazel

Bazel builds the C++ and runs every check and test
([ADR 0090](../adr/0090-the-build-and-the-checks-move-to-bazel.md),
[the spec](../specs/archived/bazel.md)); every task of `just` but the plain
checks runs through it. Bazel 9.3.3 is `tools/bin/bazel`, never another on the
`PATH`: its own release binary, pinned in `tools/checksums.txt` and fetched into
`tools/.pixi-bin/` by `bash tools/fetch.sh`, as pixi and gitleaks are, and
proved before each command with them. It embeds its own JDK and runs as a
server, as Bazel is meant to. conda-forge's package was not taken: it is a
wrapper that needs a JDK package, runs every command in `--batch` and reports
9.3.2. `.bazelversion` at the root names the same version, so a Bazel started
some other way (bazelisk, an editor's plug-in) asks for it;
`tests/checks/test_tools_fetch.py` holds it to `tools/checksums.txt`'s Bazel
lines, so a move of Bazel moves both in one commit. Bazel's own checks
(`engine/bazel/checks.bzl`, one test a kind a directory) print, after each
failed step, its own `Fix:` line: `just fmt local all` for a formatter,
`just fmt local bazel` for a Bazel file, an edit at the lines named for the
others. `just fmt local bazel` (and `all`) runs buildifier's formatting, its
lint off, over every Bazel file git lists.

**The Xcode Bazel builds with.** Every Bazel command `just` starts has
`DEVELOPER_DIR` set to the Xcode `tools/expected.toml` names, as the tools'
proof finds it, so a bare `xcode-select` to another Xcode changes nothing that
Bazel builds through `just` (ruling 9 of part 7a's plan); `.bazelrc` passes it
to the tests (`--test_env=DEVELOPER_DIR`), and the toolchains read it before
`xcode-select`. A bare `tools/bin/bazel` typed outside `just` takes
`xcode-select`'s Xcode instead: where the two differ it builds with another SDK
and shares none of `just`'s cached results. Type it with the proved Xcode, or
through `just`; `bash engine/bazel/full.sh` exports it by itself.

The workspace is at the root: `MODULE.bazel` names each rule set's version,
`MODULE.bazel.lock` (committed) holds each one's checksum, and `.bazelrc` gives
every command `--lockfile_mode=error`, which reads the lock and never rewrites
it. A rule set moves by hand, in a commit of its own (ADR 0086): edit its
version in `MODULE.bazel`, then
`tools/bin/bazel mod deps --lockfile_mode=update`. `.bazelignore` keeps the
build folders, the environments, the tools and the submodules (which carry Bazel
files of their own) out of the workspace.

Bazel's output root, disk cache and repository cache are in the cache root
(above): `bazel/`, `bazel-disk/` (bounded to 40 GB and 30 days unused) and
`bazel-repo/`, which holds the rule sets'
downloads. Each is a row of [the stores](stores.md). Once fetched, a build
needs no network:

```sh
tools/bin/bazel fetch //...
tools/bin/bazel build //... --repository_disable_download
```

The first command fetches what the targets need into the repository cache; the
second builds with downloads refused. `just setup` runs the first. It was run on
2026-12-03 once the groups core, raw and crash had targets, with a fresh output
base and an empty repository cache: the fetch took 130 MB of rule sets, and the
build of every target then passed with downloads refused (the submodules are
local repositories, never downloaded). Bazel's own Python joined on 2026-12-04
(`//engine/bazel/python`): rules_python (14 MB), its Python 3.12 for this
machine alone (120 MB unpacked, the repository
`python_3_12_aarch64-apple-darwin`; no other platform's is fetched), and the
wheels `uv.lock` names for nanobind (1.3 MB) and numpy (39 MB unpacked), in the
hub `sqlearn_pypi`. The repository cache grew from 162 MB to 328 MB, and a fresh
output base then fetched all of it with downloads refused. The two wheels'
SHA-256 are `uv.lock`'s, not `MODULE.bazel.lock`'s: `pip.parse` reads them from
it, and a wheel whose bytes differ fails its fetch on the checksum (tried
2026-12-04). Python 3.13 and 3.14 joined the same day, for the Python tests of
the full tier (`tools/bin/bazel test --test_tag_filters=full //tests/...`):
their interpreters (the repositories `python_3_13_aarch64-apple-darwin` and
`python_3_14_aarch64-apple-darwin`, about 120 and 130 MB unpacked) and each
package's wheel for them in the same hub, pinned as 3.12's are: the interpreters
by rules_python's own checksums, which `MODULE.bazel.lock`'s checksum of
rules_python holds, the wheels by `uv.lock`'s. The module is one for every
version (`cp312-abi3`), built at 3.12 whatever version a test runs on
(`engine/bazel/release.bzl`). The by-change tier needs them fetched too:
`//engine/bazel/tests:python_versions_test` and the analysis tests of 3.13's and
3.14's folders are not tagged `full`. `bazel fetch --all` is not the way: it
fetches every repository any rule set names, every platform's JDK among them,
past 13 GB.

Bazel does not see a tool outside the workspace by itself, so the tools'
identity stands for them: the repository `@sq_tools_identity`
(`engine/bazel/toolchain/identity.bzl`) holds the SHA-256 of this machine's part
of `tools/pixi.lock` (each package's URL and SHA-256), of the packages installed
under `tools/.pixi` (one line a package, from the files of
`tools/.pixi/envs/default/conda-meta`), of `tools/expected.toml` and of
`xcodebuild -version`. Every C++ tool and OpenBLAS's step have it among their
inputs, so a tool that moves reruns them. The tools that run are those
installed: a package installed and not locked, or locked and not installed (the
same name and version of another build among them), fails every build with
`Fix: bash tools/fetch.sh`, and the folder is watched, so a package installed or
taken away is seen at the next command. The tests take three more tools that
are outside the lock, `just`, `uv` and `git`, found on the `PATH` Bazel's
client sees (Homebrew's `just` and `uv` on this Mac): the repository
`@sq_test_tools` (`engine/bazel/toolchain/test_tools.bzl`) links them, links
the checkout's `tools/bin`, writes the versions they print, and writes an
identity of its own, the SHA-256 of the tools' identity and those versions. The
tests have it among their inputs and the C++ does not, so a moved uv reruns the
tests and recompiles nothing. When one is missing, every target that takes it
fails with the line that installs it (`brew install just`, `brew install uv`,
`install git`). `//engine/bazel/tests:pins_test` runs that `git`. The tests
that read a binary's symbols or its ELF headers run the lock's `llvm-nm` and
`llvm-readelf` (`@sq_locked_llvm//:nm` and `:readelf`, each with the tools'
identity), which read Mach-O and ELF alike, never the system's `nm`. Every
failure of these repositories ends with a `Fix:` line for the system it failed
on (`//engine/bazel/toolchain/tests:toolchain_failures_test`).

`just test local engine` runs the engine's tests: each group's program, the
tests that must fail to compile, the canaries and Bazel's own rules' tests, in
`dev` (the default) or the flavour `flavor=` names, the checks and the full tier
left out (`validation/_bazel.py`'s `CXX`). `tools/bin/bazel test //engine/...`
runs every test under `engine/`: under `--config=llvm` those of DuckDB's
libraries, the extension, the module and the SQL tests are skipped, and on macOS
the four that run on Linux alone (`conda_config_test`, `sandbox_test`,
`openblas_records_test`, `module_linux_test`; on Linux, macOS's alone are
skipped in their turn). A bare `tools/bin/bazel build //engine/...` builds the
sanitized DuckDB too on macOS, minutes cold; `just build local engine` builds
what `test local engine` tests, and never it. Bazel builds DuckDB, its
extensions, duckdb-python's objects, nanobind and DuckDB's test runner from the
submodules (`//engine/bazel/duckdb`, `@duckdb_python`, part 5 of
[the build loop](../plans/archived/2026-12-10-build-loop.md)), one unity group a
compile, in its sandbox, in the release flavour whatever the command names, with
Xcode's clang alone on macOS (incompatible under `--config=llvm`, so DuckDB is
never compiled by a second compiler; the sanitized DuckDB, macOS's full tier, is
the locked LLVM's in sanitize) and DuckDB's own flags. Its objects are kept by
Bazel's caches as ours are; a compile reruns when its sources, a pin or its
flags change, never for an edit of ours. A fresh clone's first build compiles
DuckDB once. DuckDB's CMake step and its ccache, which did this before, are gone
(ADR 0093).

Bazel builds the rest of the module itself, file by file, against DuckDB's
headers from the submodules: sqlearn's extension
(`//engine/extension:sqlearn_extension`) and the bindings
(`//engine/src/bindings:bindings`) with our flags, then the module
`//engine/module:_duckdb` (`_duckdb.abi3.so`) and the folder
`//engine/module:site`, which puts it beside `duckdb/` and `sqlearn/`, under
Bazel's own Python (`//engine/bazel/python`: rules_python's Python 3.12, and
nanobind and numpy from `uv.lock`); `just build local module` copies that folder
into `build/module/` for `.venv`. Each SQL test file of
`engine/extension/test/sql` is a target of its own,
`//engine/extension:sql_<file>`, run by DuckDB's runner
`//engine/sqllogic:unittest` (`just test local sql`). After one changed line of
an extension's source,
`tools/bin/bazel test //engine/extension:sql_sqlearn_gram` compiles that file,
relinks the runner and runs the file, in about 9 seconds (2026-12-04, under
load), DuckDB untouched.

A flavour is the output folder's
suffix (`--platform_suffix`, set by `--config=dev`, `--config=release` and the
others of `.bazelrc` alone), so each flavour builds in a folder of its own,
`bazel-out/darwin_arm64-fastbuild-dev` or `…-release`. What must come from the
release whatever the flavour (DuckDB, the module, the site and the SQL
tests' runner) goes through the transition of `engine/bazel/release.bzl`, which
lands in that same `…-release` folder. Never pass `--platform_suffix` yourself:
an unknown flavour fails the build with a `Fix:` line. A command that names no
test fails: a target that does not exist exits 1, as does a pattern matching
nothing; a pattern matching targets but no test (`//engine/src/core:core`) exits
4, "No test targets were found".

`just test local python` runs the Python tests, one target a test file
(`engine/bazel/pytest.bzl`), on Bazel's Python 3.12, by change; the full tier
adds the slow twins, `<name>_slow`, and each file on 3.13 and 3.14,
`<name>_py313`, `<name>_py314` ([the Python versions](python-versions.md)). Each
runs from a copy of the files it declares, with the network off and `HOME` its
own; a test that skips without its target allowing it fails (the spec's §6.7).
After an engine edit only the tests that import sqlearn rerun; none of
`//tests/...` is marked `external` now. With `//...`, the `external` tests run
every time: `//:checks_cover_test` and `cmake_files_test` on macOS, and
`sandbox_test` besides on Linux; `pins_test`, `external` and tagged `push`, runs
at push time instead ([the targets](testing.md), "The `external` tests").
`just build local package` runs the wheel's tests and the licence check
(`//engine/wheel:all`, `//tests/validation:test__licences`: its members, its
metadata, an install with our own installer and the smoke test,
`validation/_wheel.py`, without uv and with no other package beside it; the
licence check read from what Bazel compiled and linked), then copies the wheel
Bazel packed, `sqlearn-0+unknown-cp312-abi3-macosx_27_0_arm64.whl`, into
`dist/`; `--//engine:version=<version>` stamps it, rebuilding the few actions
that read the version and never DuckDB, which no version reaches.

On GitHub Bazel runs in `bazel.yml`, one place a run, on macOS (`macos-arm64`,
GitHub's `xcode-27`), Linux (`linux-x64`, `linux-arm64`; Linux is built and
tested on GitHub alone, ADR 0083) and Windows (`windows-x64`, `windows-arm64`),
on each branch's push through `push.yml` (the five places at once, by change, no
wheel; [ADR 0095](../adr/0095-github-runs-bazel-on-each-push.md)), each Monday
through `weekly.yml` (the five places at once, the full tier, warm, macOS and
Linux with the wheel), started by `just <task> <where> ...` (one run a place,
its table printed here) or by hand:
`gh workflow run bazel.yml --ref <branch> -f place=linux-x64`, and the run's id
from `gh run list --workflow bazel.yml`, never from that command's answer. With
its default inputs it runs the by-change tier of `//...` under `--config=ci`,
then the wheel's tests and the licence check, then on Linux
`validation/_manylinux.py --tried`, which shows the wheel to auditwheel in the
pinned manylinux image and installs and imports it there on CPython 3.12, 3.13
and 3.14, without repairing it; `-f types='test:python test:engine'` narrows the
tests to those types, named as `task:type` and resolved on the runner
(`just runner bazel select`; the default is `//...`), `-f wheel=false` leaves
the wheel out, `-f tier=full` runs the full tier's rows of the place
(`engine/bazel/full.sh`) instead, `-f flavor=` another flavour of the by-change
commands, `-f cold=true -f version=<v>` the release's own configuration (no
cache, the wheel stamped), and `-f lock=true` updates `MODULE.bazel.lock` with
the place's facts (`bazel mod deps --lockfile_mode=update`) and uploads it as
the artifact `lock-<place>`. The runner fetches the locked tools as the Mac does
(`bash tools/fetch.sh`), allows the user namespaces Linux's sandbox needs
(`kernel.apparmor_restrict_unprivileged_userns=0`, on that throwaway runner
alone; `//engine/bazel/tests:sandbox_test` fails a run that falls back to no
sandbox), and holds uv at 0.13.13, so a new uv does not rerun every Python test.
Bazel's disk cache and its downloads travel between runs as one Actions cache
entry a place ([the stores](stores.md)), so a run is by change. Its build events
and test logs are the artifact `bazel-<place>-<run>`, and the wheel and the
module's map `wheel-<place>-<run>`; `just runner bazel tested <bep.json>` lists
each test of a run, run or cached. On Linux the locked Clang compiles
everything, its settings file adding the lock's sysroot and linker alone
(`//engine/bazel/toolchain/probe:conda_config_test`); OpenBLAS's step
(`//engine/bazel/blas:step`) builds outside the sandbox.

uv is the only package tool
([ADR 0001](../adr/0001-uv-for-python-packaging.md)); `just` runs the recipes
([ADR 0008](../adr/0008-just-task-runner.md)).

## The recipes

One grammar, `just [options] <task> <where> <what ...> [fast | deep | sweep]`,
read by `validation/_words.py` and run by `validation/_command.py`
([the spec](../specs/archived/justfile.md)). The root `justfile` explains it,
each file under `just/` explains its task, and `just --list` names every
command.

| Task | Types |
|---|---|
| `check` | `format`, `lint`, `spelling`, `typing`, `docstrings`, `analysis`, `includes`, `headers`, `links`, `libraries`, `lockfile`, `secrets`, `devdata`, `stubs`, `commits`, `attribution`, `workflows`, `leftovers`, `files`, `vulnerabilities` |
| `test` | `python`, `engine`, `sql`, `sanitize`, `leaks`, `fuzz`, `mutate`, `coverage` |
| `validate` | the library's areas: `gram`, `linalg` |
| `build` | `engine`, `module`, `package`, `docs`, `site`, `stubs`, `api`, `results`, `database` |
| `fmt` | `python`, `markdown`, `engine`, `bazel` |
| `fetch` | `inventories` |
| `bench` | the benchmarks' names: `bench_buffer`, `bench_dist`, `bench_hardening`, `distributions`, `duckdb_builds`, `gram`, `linalg`, `bench_linalg` |
| `clean` | `stale`, `builds`, `caches` |

`verify <where>` is everything: `check`, `test`, `validate` and `build`, but the
types a hand asks for. The plain commands are `setup`, `doctor`, `stores`,
`upgrade`, `compilers`, `crash-report` and `pre-commit`; `runner` and `release`
are the workflows'. A name that starts with `_` is a step no one types: a type's
own recipe (`_test-engine`) or a part of one. Each type's recipe says in its
`[metadata]` whether Bazel runs it (`bazel`: a command's Bazel types run in one
Bazel run, `validation/_bazel.py`, each its own row of the closing table),
whether it is a row of the full tier's `full.sh` (`rows`), whether it is the
full tier's alone (`full`) and whether `verify` leaves it out (`by-hand`).

`just flavor=<flavour> test local engine` (and `build local engine`) runs our
C++ in a flavour of `.bazelrc`: `dev` by default, `debug`, `release`, `profile`,
`tsan`, `lsan`, `tysan`, `fuzzing`, `coverage` and `mutate`
(`engine/bazel/flags.bzl` names which each system builds). On macOS `lsan`,
`tysan`, `fuzzing`, `coverage` and `mutate` build with the locked LLVM alone
(`SQ_NEEDS_LLVM`), and `just` adds `--config=llvm` before them, as `full.sh`'s
rows do; by hand, name both (`--config=llvm --config=lsan`). A command's Bazel
types share its one flavour; `preset=`, the old option, is refused with
`Fix: just flavor=<value> ...`. The flavour gives our sources their optimisation
and debug levels, hardening and sanitizers (`engine/bazel/flags.bzl`, the one
place our flags are written); DuckDB keeps CMake's Release defaults and DuckDB's
own flags (flags.bzl's `SQ_DUCKDB_*`), none of ours. `just compilers` prints
which C++26 features each compiler here has; rerun it after an Xcode or compiler
update.

`just dry=yes bench local all` lists the benchmarks out of date and runs none.
`just bench local <name> deep` runs one and records its time, cores, memory and
load, only after Tomas's go-ahead, which names it, its time and its weight
([ADR 0072](../adr/0072-benchmarks-run-on-tomass-go-ahead.md)); `just
profile=yes bench local <name>` records one under samply the same way; `just
bench local all` runs every due one in turn on an idle machine, on one go-ahead
([ADR 0081](../adr/0081-one-go-ahead-runs-the-queue-on-an-idle-machine.md); see
[testing](testing.md)).

Which command runs when (a commit, a merge, work done, a release) is in
[the tiers' table](testing.md). Every command ends with a table of what passed,
failed or was skipped and why, kept in `sqlearn-checks/logs/` of git's common
directory, the ten newest. `just fmt local all` is the only command that
reformats your files.

## The pre-commit hook

`.githooks/pre-commit` exports the files going into the commit, the index git
hands it, to a temporary directory, and runs `just pre-commit` there against the
repository's own `.venv`. That is the linting, ty, the spelling, the docstrings'
signatures, the lockfile, buildifier's formatting of the Bazel files
(`_bazel-format`, its lint off, so a commit of a Bazel file is clean without a
Bazel run) and gitleaks (a key, a token or a password in the files committed). A
failure refuses the commit, and the message names the recipe and the cure:
`just fmt local all` for formatting, `just fmt local bazel` for the Bazel files
alone, `uv lock` for the lockfile, `uv sync` for a missing tool, and
`just build local module` for a check that imports the built module. It checks
the files in the commit, not the files on disk, so another agent's unfinished
file in the same working tree refuses nothing. It runs no tests; the tests of
what the commit touches are yours to run before a commit (`CLAUDE.md`'s
"Checks", ADR 0090). A failure HEAD already carries refuses every commit on its
branch but the one that mends it. Where `just` is not found, the commit is
refused with the cure, `brew install just uv`. A checkout with no `.venv` is
refused too, since the hook would have nothing to run the checks with; the cure
is `just setup` in that checkout.

Before those checks, the hook asks `just loop`'s record of passes
(`validation/_passes.py check-index`, run by `.venv`'s Python with `-I`) for the
staged content's tree, the index git hands it, so a partial commit or a merge is
asked of its own tree (ADR 0094). When the loop passed exactly that content on
macOS, only the secrets scan runs (`just _secrets` over the exported index), and
one line says so:
``pre-commit: the staged content (tree <tree>) passed `just loop` on macOS; only
its secrets scan ran, and passed.`` The scan stays because the loop scans its
checkout's index while the record keys the working files, untracked ones too.
With no pass recorded, the checks above run and, when they pass, one line says
no pass is recorded: such a commit is allowed, and the push waits for the loop.
A record the hook cannot read never refuses a commit: the checks run, and the
line says why.

A merge that completes without conflicts runs git's `pre-merge-commit` hook
instead of `pre-commit`. `.githooks/pre-merge-commit` hands over to
`.githooks/pre-commit`, so a merge commit gets the same checks on the merge's
result. A merge that stops on a conflict is committed with `git commit`, which
runs `pre-commit` itself.

## The pre-push hook

`.githooks/pre-push` reads git's lines of what is being pushed and refuses the
push unless each pushed ref's tip, a tag peeled to its commit, has content that
passed `just loop` on macOS, Linux arm64 and Windows arm64
(`validation/_passes.py check-push`, ADR 0094). Only the tips are asked: the
commits before a tip need nothing more than the pre-commit hook, and GitHub
checks every push. A deleted ref needs nothing. A refusal names the ref, the
commit, its tree and the platforms missing, and ends with
`Fix: just loop with that commit checked out, with a clean working tree`; a
record it cannot read refuses too. The loop records the working tree's content,
so its last line says whether that is HEAD's: when uncommitted or formatted
files make it differ, commit them (the pre-commit hook trusts the pass), then
push. There is no override: a machine that is down fails the loop, and the push
waits until it runs. Then it runs `//engine/bazel/tests:pins_test`, refusing the
push when a pin has moved. A checkout without `tools/bin/bazel`, `.venv`'s
Python or `validation/_passes.py` is refused with a `Fix: just setup` line. The
push into the Windows machine's own clone skips it (ADR 0092).

## The commit-message hook

`.githooks/commit-msg` checks the message with commitlint against
`commitlint.config.mjs` at the root, the one place the rules are kept. A message
that follows Conventional Commits passes; a warning is shown and never refuses a
commit; a broken rule refuses it. A merge, revert, cherry-pick or rebase in
progress passes, since git wrote that message, or it was checked when it was
written. In an interactive rebase the hook reads the step being run, the last
line of `rebase-merge/done`: a `reword`, and any commit made at an `edit` stop,
is a message written now and is checked; every other step passes. Where
commitlint is not found, the commit is refused with the cure,
`Fix: bash tools/fetch.sh`: on macOS it takes the locked commitlint and no
other. A `fixup!` or `squash!` subject is refused by design, since the rules
ignore nothing; reword it, or fold it in before committing.

Never skip a hook with `--no-verify`.

## The editor tools

clangd, the locked LLVM's, is the language server for the C++. The root
`.clangd` points it at Bazel's compile database, `compile_commands.json` at the
checkout's root (git ignores it), which `just build local database` writes
(`tools/bin/bazel run //engine/bazel:compile_commands`, part 6 of
[the move to Bazel](../specs/archived/bazel.md); `.clangd` moved to it in part
7). It holds one entry a unit of the clang-tidy tests: the groups and their
tests in the flavour the command names (`dev` by default), the benchmarks, the
bindings and the extension in `release`, as Bazel builds them, so every
directory of our C++ has its flags in the one database. Each line is Bazel's own
compile line, read as clang-tidy's tests read it
(`engine/bazel/compile_lines.py`): a group's headers found at their
`engine/src/` paths, never at the links Bazel makes under `bazel-out/`, the
source and its folders in the checkout, and Bazel's own folders under the
execution root, which the entry's `directory` names through the checkout's
`bazel-out` link (without the link it refuses, with
`Fix: tools/bin/bazel build //...`). Build the flavour it reads first
(`tools/bin/bazel build //...`, or `--config=<flavour>` for another): the run
builds only the units' files, so the generated headers under `bazel-out/` and
the folders under `external/` that the lines name exist only once a build has
made them, and clangd finds no header there before. Run it again after a new
source or a changed flag: a new source has no compile flags until then. The
database is macOS's default toolchain's alone (Xcode's clang, part 6's ruling).
clangd does not index or check the submodules or the build's outputs, nor the
tests that fail on purpose (`must_not_compile`, `must_not_pass_tidy`, `canary`).
Its index goes in a `.cache/` at the root, beside the database. Claude Code's
`clangd-lsp` plugin starts the `clangd` first on the PATH, so link the locked
one there once per machine, from the checkout
(`ln -sf "$PWD/tools/.pixi/envs/default/bin/clangd" ~/.local/bin/clangd`),
leaving the rest of the environment off it: its `bin` holds a linker.

To check it, once the plugin has started clangd:
`ps -o args= -p $(pgrep -x clangd)` shows only `clangd --background-index`,
since the plugin starts it by name, so
`lsof -p $(pgrep -x clangd) | awk '$4=="txt"{print $9; exit}'` names the binary,
which must be under the checkout's `tools/.pixi/`, not `/usr/bin/clangd`. After
a few minutes `ls .cache/clangd/index | wc -l` is non-zero, and no `.cache/`
exists in `engine/`. `tools/.pixi/envs/default/bin/clangd --check=<file>` from
the root shows which database and command a file gets.

CodeGraph indexes sqlearn's own code,
`engine/` included; the root `codegraph.json` leaves out the submodules
(`engine/duckdb-python/`, `engine/third_party/`).

## Where work runs

Work is on the laptop for now. On GitHub, what needs no build runs by itself on
each push (`checks.yml`), `bazel.yml` runs by change on the five places on each
branch's push (`push.yml`), the vulnerabilities are looked up and `bazel.yml`'s
full tier runs, warm, on the five places each week (`weekly.yml`), and the
site's deploy runs on each push to `main`; every other build and `verify` starts
by hand ([the actions' spec](../specs/archived/github-actions.md), §5.1). A
place other than `local` is started from here, on the branch checked out, once
it is pushed: `just test linux x64 python`, `just verify everywhere`; it needs
`gh`, signed in, prints each run's address, waits, and ends with the run's
table. The push it needs also starts `push.yml`, so the ref runs `bazel.yml`
twice at once: by change for the push, and for the command. What a place is
and what runs there on which machine is one table,
`validation/_places.py`: `everywhere` is `macos-arm64`, `linux-x64` and
`linux-arm64`; Windows is in it and outside `everywhere` (`just verify
windows` runs its two places) until its port resumes (#89).

Every job's first step after `just` is installed is `just runner check`, given
GitHub's own names for the runner (`runner.os`, `runner.arch`): it compares them
with what `uname` says on the machine and stops the job when they differ, so
another processor served under a runner's name builds nothing, and on macOS it
refuses a process Rosetta translates. No job is emulated: each platform's wheel
is built on a runner of that platform. The `prepare` action then installs the
place's tools (the `just runner tools` recipes: on macOS and Linux the locked
ones, by `bash tools/fetch.sh`) and writes its environment. On Linux Bazel
compiles with the locked Clang alone (ADR 0085), the release's wheel too.
`just build local package` there needs Docker, which the runners have: the wheel
is tagged by the manylinux image's auditwheel and tried in it on three Pythons,
with the network cut (`validation/_manylinux.py`; the images, by their digests,
are in `tools/images.txt`). `SQ_LLVM_ROOT`, set anywhere, moves the LLVM the
toolchain, the justfile and the checks use. Bazel's caches travel between runs
as one Actions entry a place ([the stores](stores.md)). There is no bootstrap
for Claude Code web sessions; the hooks, the reviewer and
`just verify local deep` are the net, and Windows is a known gap until it has
its own crash handler. See
[the spec's out-of-scope list](../specs/archived/foundation.md).
