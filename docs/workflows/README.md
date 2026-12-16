---
type: guide
tags: [workflows, diagrams, drawio, ci, github-actions, bazel, verification]
summary: "Index of draw.io diagrams documenting every local and GitHub CI run (setup, hooks, verify tiers, workflows), with a colour legend and a note on keeping them in sync with the justfile and workflows."
related: [justfile]
mdindex: [type=83ca68, tags=953b67, summary=a172a3, related=e212eb, qmd=cc26b2]
qmd: {metadata: {type: guide, tags: [workflows, diagrams, drawio, ci, github-actions, bazel, verification], archived: false}}
---

Diagrams of every run, one draw.io file each: open them in the draw.io app
(or its VS Code extension) and edit them there. Each is drawn top to bottom;
boxes side by side run at the same time, and a grey bar marks where every
piece above has finished. The colours are in each diagram's legend: blue is
run by Bazel and cached, grey a plain command with no cache, orange changes
your files, green runs on a GitHub runner, red stops everything when it fails,
dashed purple runs only in the full tier or on a condition.

| File | The run |
| --- | --- |
| `00-overview.drawio` | every run below, and who starts it |
| `01-setup.drawio` | `just setup`, once a clone |
| `02-everyday.drawio` | the order of everyday work on the Mac |
| `03-commit-hook.drawio` | `git commit`: the pre-commit and commit-msg hooks |
| `04-verify-local.drawio` | `just verify local`, the by-change tier |
| `05-verify-deep.drawio` | `just verify local deep`, the full tier |
| `06-github-checks.drawio` | `checks.yml`, on every push |
| `07-github-bazel.drawio` | `bazel.yml`, the build and tests on one place |
| `08-github-site.drawio` | `site.yml`, the documentation site |
| `09-github-scan.drawio` | `scan.yml`, CodeQL |
| `10-github-weekly.drawio` | `weekly.yml`, each Monday |
| `11-github-release.drawio` | `release.yml`, on a tag |
| `12-github-clean.drawio` | `clean.yml`, the caches' cleaning |
| `13-after-a-change.drawio` | the steps after a code change, one by one, before a push |
| `14-after-a-change-atomic.drawio` | the same, each command opened up into every step it runs |
| `15-proposed-staged-local.drawio` | superseded by 16 (kept until it is archived): the first sketch of the staged local run |
| `16-proposed-day-to-day.drawio` | decided 2026-12-10, not built yet: change, loop, commit and push, each check run once per content |

Drawn on 2026-12-09 from `justfile`, `just/*.just` and
`.github/workflows/*.yml`. When one of those changes what runs or in what
order, its diagram changes in the same commit.
