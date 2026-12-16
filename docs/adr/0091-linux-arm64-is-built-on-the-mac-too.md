---
type: adr
tags: [linux, arm64, build, container, sandbox, security, macos, ci]
summary: "Decision to also build and test Linux arm64 on the Mac inside an Apple `container` machine as a fast pre-push loop, with the machine's configuration and security trade-offs."
related: [docs/adr/0083-linux-and-windows-on-github-alone.md, docs/specs/archived/build-loop.md, docs/plans/archived/2026-12-10-build-loop.md, docs/architecture/stores.md, docs/adr/0082-every-store-has-an-owner-and-a-cleaner.md, tools/linux-vm/image.txt]
mdindex: [type=0fc814, tags=4560eb, summary=a55fc7, related=600435, qmd=f7a1bb]
qmd: {metadata: {type: adr, tags: [linux, arm64, build, container, sandbox, security, macos, ci], archived: false}}
---
# 0091: Linux arm64 is built on the Mac too

Status: accepted (2026-12-11). Amends
[ADR 0083](0083-linux-and-windows-on-github-alone.md). Decided by Tomas on
2026-12-10 ("when mac all passes, next is same loop but for linux arm64"); the
design is [the build loop's spec](../specs/archived/build-loop.md), part 3, and
the tool, the bounds and the security choices below are the agent's, for his
review.

## Context

ADR 0083 had Linux and Windows built and tested on GitHub's runners alone. A
round of Linux work was a push and a wait of 5.5 to 9.8 minutes for GitHub's
`linux-arm64` by change. The Mac is arm64, so a Linux arm64 machine on it runs
natively, with no emulation.

Apple's `container` (1.7.1) and Lima were the two candidates, `container` tried
first and Lima kept if it stumbled. The probe (task 2 of part 3, in
[the build loop's plan](../plans/archived/2026-12-10-build-loop.md), "Measured")
answered every question the design rested on: a cold `just test local engine`
took 138.6 s, one changed line of `error.cpp` rebuilt and tested in 9.3 to 9.5
s, a run with nothing changed in 1.7 s, the shared folder cost 2.9 s against 0.2
s on a disk of its own for 319 MB, and a stopped machine gives its memory back
(2.7 GB idle and 3.4 to 4.3 GB building, gone after the stop). Lima was not
needed.

## Decision

- **Linux arm64 is also built and tested on the Mac**, in a machine of Apple's
  `container`, driven by `just test linux-vm ...` (and the other tasks). It
  stands for GitHub's `linux-arm64` place; the place on GitHub is still where
  Linux is proved, and Linux x64 and Windows stay on GitHub alone, as ADR 0083
  has them. The rest of ADR 0083 holds: Tomas's Mac builds and tests macOS
  for what it ships, and the Linux machine is a fast loop before a push.
- **The machine**: Ubuntu 24.04 LTS arm64, the base image pinned by digest
  beside GitHub's runner (`ubuntu-24.04-arm`) in `tools/linux-vm/image.txt`,
  its packages from a dated snapshot of Ubuntu's archive, 8 GB of memory and 6
  cores, **one loop at a time** (a lock, one machine for every checkout). The
  compiler, libstdc++, Python and Bazel are the locks', as everywhere
  (ADR 0084), fetched into the machine's volumes; the machine is stopped after
  every run.
- **The checkout is shared** at its own path, with Linux's own folders
  (`tools/.pixi`, `tools/.pixi-bin`, `.venv`, `build`) as volumes laid over it
  and its caches on a volume mounted at the Mac's cache root path, so the
  wrapper writes the same `.bazelrc.cache` bytes. **Nothing the machine does
  may change what the Mac's own commands see.** Every store has an owner, a
  bound and a cleaner, [on the stores page](../architecture/stores.md)
  ([ADR 0082](0082-every-store-has-an-owner-and-a-cleaner.md)).

## Security choices

- **`--masked-path NONE --read-only-path NONE`.** Bazel's `linux-sandbox`
  mounts a `/proc` of its own in a user namespace; `container` masks parts of
  `/proc` by default, and the mount is then refused ("Operation not
  permitted"), so Bazel registers no `linux-sandbox` and the tests run
  unsandboxed. With the lists emptied (both flags are experimental in 1.7.1),
  `//engine/bazel/tests:sandbox_test` passes. The cost: the machine's `/proc`
  is not masked. The machine runs our own build of our own checkout, listens
  for nothing, and has nothing of the Mac mounted but the checkout and its own
  volumes.
- **`safe.directory '*'`** in the machine's system git configuration. virtiofs
  shows each shared file as owned by whoever looked it up, for about a second
  (a stat as root made git refuse the checkout as of dubious ownership, the
  next second not): the owners flip by an artefact of the share, not because
  anyone else owns the files. The machine has one user and one checkout, so
  trusting every folder takes nothing away. A pattern is no help: git 2.43
  matches a worktree's top folder exactly.
- **The image's first apt fetch checks no TLS peer.** The base image has no
  certificates, so `ca-certificates` is fetched once with `Verify-Peer=false`:
  what it brings is still checked by apt's archive signatures (every index
  against Ubuntu's archive key by `signed-by`, every package against its
  index), and a second step reinstalls `ca-certificates` over checked TLS, so
  the copy kept is the second fetch's.
- **uv's and just's archives are pinned** by version and SHA-256 in
  `tools/linux-vm/image.txt`, each checked before it is opened, the versions
  those GitHub's places set up.
- **Every command in the machine runs as uid 501, the Mac's own, never root.**
  A root lookup of the shared folder flips the owners git sees. Root runs once,
  in a machine of its own with no share and no path of the checkout, to give
  the new volumes to uid 501 and remove their `lost+found`.

## Consequences

- A round of Linux arm64 work is seconds to minutes on the Mac, and a push to
  GitHub proves it.
- The machine adds stores to the Mac: about 10 GB on 2026-12-10, bounded by
  the volumes' sizes (60 GB for the caches, 18 GB for a checkout's four
  overlays); each is a row on the stores page, with its cleaner. The daily
  clean removes the volumes of a checkout that is gone and the images of an
  older tag; the machine's caches are cleaned inside it by part 1's clean.
- `container` is Apple's, installed by Tomas, and experimental in the two
  flags above: a release that changes them or the shape of `container inspect`
  is met by the tests, which name it with a `Fix:` line.
