---
type: task
tags: [disk, windows-vm, linux-vm, parallels, container, uv, pixi, tooling, cleanup]
summary: "Plan to find what fills the Windows VM's C: disk and the Linux machine, what of it sqlearn does not need, and whether uv or pixi alone could do both their jobs: investigation first, each removal on Tomas's word."
related: [docs/architecture/stores.md, docs/architecture/setup.md, docs/plans/archived/2026-12-21-clean-after-merge.md, docs/adr/0084-the-tools-are-locked-by-pixi.md, docs/adr/0001-uv-for-python-packaging.md]
qmd: {metadata: {type: task, tags: [disk, windows-vm, linux-vm, parallels, container, uv, pixi, tooling, cleanup], archived: false}}
mdindex: [qmd=e70d57]
---
# Slimming the machines, and one package manager or two

**Goal:** Find what takes the Mac's disk, memory and time in the two machines
and in the tooling, and what of it sqlearn does not need, with each saving
measured; then remove what Tomas approves.

**Asked by Tomas (2026-12-21, before the night):** why the Windows VM's `C:` is
so big (46.7 GB on the Mac, 42.2 GB used inside, after the trial of the clean
after a merge), whether software not needed can be uninstalled and Windows made
faster and lighter on memory; why the Linux machine takes 45.8 GB when Linux
needs little; whether both need every app and library they hold; and why both
uv and pixi, when pixi can install from PyPI too. "Make a plan, and then use
subagents to do it all for me."

**How it runs:** Part 1 is investigation only: subagents measure and read,
change nothing, and report; the controller writes their findings, each
proposal with its saving, its cost and its risk, into
`docs/questions/slimming-the-machines.md`. Part 2 removes what Tomas approves
there, one change at a time, each proven by `just loop` passing after it.
Nothing is uninstalled, deleted or reconfigured before his word: a removal
inside a VM is hard to undo.

## Part 1: investigation (subagents, overnight 2026-12-21)

- [x] **The Linux machine** (one subagent, before the Windows one: one machine
  at a time): the 45.8 GB by part (the cache volume, the overlay volumes, the
  machine's root, the images, `container`'s own folders); what the image
  installs (`tools/linux-vm/Containerfile`) and which of it the builds use;
  whether the volume, 18 GB after the trial, holds anything beyond the cache
  root's bounds.
- [x] **The Windows VM** (the same subagent, after Linux): what fills `C:` by
  folder (Windows itself, `WinSxS`, the page file, hibernation, Visual
  Studio's Build Tools and their components, the SDKs, Git, uv's Pythons, the
  user's profile, Windows Update's leftovers, restore points); which Visual
  Studio components and Windows features the builds use (`engine/bazel`,
  `@sq_msvc`, `docs/architecture/setup.md`) and which they do not; what runs
  at start and in memory (services, apps, Defender's scans of the Dev Drive)
  and what could be turned off; whether 8 GB of memory and 6 cores are
  needed; why `D:` stays 23 GB above what ReFS uses after compaction.
- [x] **uv and pixi** (another subagent, reading only): what each does here
  today (pixi: the locked tools, ADR 0084; uv: Python, the environment,
  `uv.lock`, ADR 0001); whether pixi alone could do uv's part (PyPI packages
  through pixi, the wheel's build, `uv run` in every recipe, Bazel's
  `rules_python` reading `uv.lock`, the two machines, GitHub's runners), or
  uv alone pixi's; what moving would cost (files and recipes touched, ADRs
  superseded) and save (disk, time, one tool fewer).
- [x] **The write-up** (controller): the findings and proposals in
  `docs/questions/slimming-the-machines.md`, ordered by saving, each with its
  risk and how it would be undone; `HANDOFF.md` pointing at it.

## Part 2: removals (on Tomas's word)

He chose proposals 1, 2, 4, 5, 6 and 7 (2026-12-22, "Yes, apply them"),
applied by hand the same day; their results are the question file's answer.

- [x] Applied, measured, recorded.
- [x] `just loop` on `main` after them, then `just clean merged` (his "feel
  free to run just clean merged").

## Open questions

- `docs/questions/slimming-the-machines.md` (written by Part 1): which
  proposals to take.
