---
type: question
tags: [disk, windows-vm, linux-vm, parallels, container, uv, pixi, tooling, cleanup]
summary: "Open question for Tomas: which of the measured proposals to slim the Windows VM and the Linux machine to take, each with its saving, risk and undo; and the finding that uv and pixi are both needed."
related: [docs/plans/archived/2026-12-21-slimming-the-machines.md, docs/adr/0105-the-clean-after-a-merge.md, docs/architecture/stores.md, docs/architecture/setup.md, docs/adr/0001-uv-for-python-packaging.md, docs/adr/0084-the-tools-are-locked-by-pixi.md]
qmd: {metadata: {type: question, tags: [disk, windows-vm, linux-vm, parallels, container, uv, pixi, tooling, cleanup], archived: false}}
mdindex: [qmd=2358b4]
---
# Slimming the machines: which proposals to take?

Part 1 of [the plan](../../plans/archived/2026-12-21-slimming-the-machines.md),
run the night of 2026-12-21 by two subagents, read-only: nothing was
uninstalled, deleted or reconfigured. Each proposal waits on Tomas's word;
"sure" says whether its saving was measured, read in docs, or guessed.

## The short answers

- **Linux is not big; its build caches were.** Ubuntu with its 182 packages
  is 452 MB, and the whole of Linux (image, root disk, kernel, layers) about
  2 GB; the locked tools about 2 GB more. The 45.8 GB of the morning was
  Bazel's disk cache (14), the output base (12), downloads (3), pixi's cache
  (1.8), **9 GB deleted inside and never given back** (a sparse disk image
  grows unless trimmed) and the image builder (2.4). After the trial it is
  24.7 GB.
- **Windows' `C:` is about 42.5 GB of real use**, not the 137.8 GB Windows
  shows: `C:\Mac\Mac disk` is a 95 GiB file Parallels Tools makes so `C:`'s
  free space matches the Mac's, and it takes no space on the Mac. Of the 42.5:
  WinSxS 18.2 (9.2 of it backups and disabled features), Windows 10, Visual
  Studio's Build Tools 5.0, Store apps 5.9, Edge 4.0, Delivery Optimization
  3.1, a shadow copy 2.9, Copilot 1.7.
- **Windows is lighter in memory than it looks**: with nobody signed in,
  Edge, OneDrive, Widgets, Copilot and Teams never start; idle it used 2.7 of
  its 8 GB.
- **`D:` holds 23 GB more on the Mac than ReFS uses** because ReFS gives space
  back one whole 8 MB slab at a time, and Bazel's many small files leave most
  slabs part-used: `Optimize-Volume -Analyze` found 3,878 purgeable slabs
  (about 30 GB) at 42% space efficiency.
- **uv and pixi: keep both.** Bazel's `pip.parse` reads `uv.lock` (or a
  `requirements.txt`) and cannot read pixi's lock; pixi resolves PyPI
  packages with uv built in; pixi has no Windows platform here and conda-forge
  lacks packages for Windows arm64; and no PyPI package gives the locked Clang
  23 with its sanitizer runtimes, Linux's only compiler. Either move costs
  weeks (about 100 files for pixi alone) to save about 3 GB on the Mac and one
  tool. His "move all to pixi" was conditional on pixi sufficing: not done.

## The proposals, by saving

| # | Machine | What | Saving on the Mac | Risk | Undo | Sure |
|---|---|---|---|---|---|---|
| 1 | Windows | `Optimize-Volume -DriveLetter D -SlabConsolidate`, then ReTrim, shut down, compact (could join `just clean merged`) | up to 20–23 GB | low: ReFS supports it online; may take a while | none needed | purgeable slabs measured; outcome read, untried |
| 2 | Windows | Remove Copilot and the Store apps (Teams, Clipchamp, Solitaire, Xbox, Get Help, Feedback Hub, Outlook, News, Weather, Photos, Snipping Tool, Paint, Dev Home), their provisioned copies too; Edge and WebView2 kept | 4–5 GB, then ReTrim and compact | low | reinstall from the Store | sizes measured |
| 3 | Windows | `dism /Online /Cleanup-Image /StartComponentCleanup` (no `/ResetBase`) | 2–5 GB of WinSxS's 9.2 GB of backups | installed updates can no longer be uninstalled | none | guessed |
| 4 | Windows | Turn System Protection off on `C:`, delete the shadow copy | 3.3 GB | no restore point in the VM | turn it on again | measured |
| 5 | Windows | Empty Delivery Optimization's cache, download mode 0 (no peers) | 3.1 GB, which otherwise grows back | none found | reset the policy | measured |
| 6 | Linux | Delete `container`'s image builder (`container builder delete`) | 2.2 GB | the next image build has no layer cache (7 minutes or more) | made again by `container build` | measured |
| 7 | Linux | Empty pixi's package cache after the fetch (it sits on another volume from the environment, so nothing is hard-linked: stored twice) | 1.8 GB | a download after each lock change | none needed | measured; method untried |
| 8 | Linux | The cache volume 60 GB to 40 GB (the root's bounds total 25) | caps the worst case at 40 GB, not 64 | a cold build out of space if the bounds drift; making it again costs one cold build (about 9 minutes) | make it 60 again | guessed |
| 9 | Windows | Turn off Search indexing, SysMain, DiagTrack, Edge's update tasks | tens of MB of memory, a little background CPU | low | turn them on | read |
| 10 | Windows | A Defender process exclusion for `cl.exe` and `link.exe` (each run from `C:` is scanned at launch; `D:` is a trusted Dev Drive already) | build time, unmeasured | weakens Defender in the VM | remove the exclusion | guessed |
| 11 | Windows | 8 GB of memory to 6 | 2 GB of the Mac's memory while it runs | a cold DuckDB build may run out; its peak was never measured | 8 again | guessed: measure first |

Not worth it: Linux's apt packages (under 100 MB could go; `build-essential`
and `git` are needed); Visual Studio's x64 and x86 parts (about 2.3 GB, but
they come with the core build-tools component, likely not removable alone).

## The recommendation

Take 1, 2, 4, 5, 6 and 7 (about 35 GB, low risk, each undone easily or not
needing it); 1 and 7 belong in `just clean merged` itself. Leave 3 (no undo),
8 and 11 until measured, 10 to his judgement of Defender. One flag from the
investigation: `Optimize-Volume D -Analyze`, read-only, printed "Invoking slab
consolidation"; its report says it only analysed, and `D:` still showed 12.81
GB used.

## Answer

Tomas, 2026-12-22: "Yes, apply them" (the six of the recommendation: 1, 2, 4,
5, 6 and 7). Applied the same day, by hand; sizes on the Mac (`du -k`, GB):

| # | What was done | Before | After |
|---|---|---|---|
| 6 | `container builder delete` | 24.69 (container's folder) | 22.63 |
| 7 | the Linux pixi cache emptied (1.8 GB inside, `pkgs`, `repodata`, `uv-cache`), then the volume trimmed (the one-off `fstrim`) | 18.02 (the volume) | 16.18 |
| 2 | 21 Store apps removed for every user and deprovisioned (Clipchamp, News, Bing Search, Weather, Get Help, Office Hub, Solitaire, Outlook, Paint, Snipping Tool, To Do, Dev Home, Photos, Feedback Hub, Sound Recorder, four Xbox parts, Media Player, Teams); Copilot uninstalled (its installer exited 19, its folder gone); one Office Hub package left by Windows | | |
| 4 | System Protection off on `C:`, its shadow copies deleted (301 MB by then) | | |
| 5 | Delivery Optimization's cache emptied (3.27 GB; its service stopped to empty the folder), `DODownloadMode` 0 by policy | | |
| 1 | `D:` slabs consolidated (429 s; 283 of 3,878 purgeable slabs purged), the VM restarted, both drives retrimmed, shut down, both disks compacted | `C:` 44.39, `D:` 35.76 | `C:` 40.29, `D:` 17.53 |

About 26 GB freed in all: Windows 22.3 (`D:` 18.2, most of it given up only
after the restart, as in ADR 0105's trial), Linux 3.9. `C:` uses 37.8 GB inside
now. The Linux pixi cache grows again only when `tools/pixi.lock` changes; the
others stay unless reinstalled. Not taken: 3, 8, 9, 10, 11. Proposals 1 and 7
into `just clean merged` itself: not done, his word.
