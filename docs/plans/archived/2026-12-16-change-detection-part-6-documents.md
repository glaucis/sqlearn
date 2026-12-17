---
type: task
tags: [change-detection, adr, documentation, glossary, archiving, data-key]
summary: "Part 6 plan to record the change-detection work in ADR 0101, amend ADRs 0076 and 0100, update the glossary and inventory, and archive the research, spec and plans."
related: [docs/adr/index.md, docs/adr/0100-g2-the-session-and-inputs.md, docs/adr/0076-the-learning-store-and-its-keys.md, docs/plans/archived/2026-12-16-change-detection.md, docs/specs/archived/change-detection.md, docs/questions/archived/change-detection-metadata.md, GLOSSARY.md, docs/architecture/engine-inventory.md, HANDOFF.md, CLAUDE.md]
mdindex: [type=0ebb42, tags=4312f4, summary=ae7024, related=3011d2, qmd=b447d7]
qmd: {metadata: {type: task, tags: [change-detection, adr, documentation, glossary, archiving, data-key], archived: false}}
---
# Knowing that data changed, part 6: the ADR and the documents

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

Archived 2026-12-17: built; the work is recorded in ADR 0101 (issue #115).
Task 3 Step 2 (the comment on #115 and its closing) waits on the push and
Tomas's word.

**Goal:** What parts 1 to 5 built is recorded where it lasts: one ADR on how
sqlearn knows that data changed, the glossary, the ADRs it amends, and the
issue; the research, the spec and the plans archived.

**Architecture:** Documents only. Each statement in the ADR cites the test
or the trial's finding that shows it.

**Tech Stack:** Markdown, mdindex's frontmatter, `just check local links`.

Task 0 (2026-12-17, not in the text below): fixed the parked saved-key
warning and pinned the behaviour of a relation over a frame (commits
`b0583794` and `e4574ea4`).

**Spec:**
[docs/specs/archived/change-detection.md](../../specs/archived/change-detection.md)
§6 and §10.

## Global Constraints

The [index plan](2026-12-16-change-detection.md)'s, all of them, and:

- British English in prose, American spelling in identifiers (ADR 0010);
  Markdown wrapped at 80 columns by `just fmt local all`.
- An archived file is moved with `git mv` into `archived/` beside it, its
  links fixed in the same commit, and not edited afterwards but its status
  line (CLAUDE.md, "Archiving").
- Nothing is claimed that no test or finding shows; what parts 2 to 5 left
  untried is listed as such.

## Review Focus

1. The ADR's table per kind matches what the code does after part 5,
   including what stays hashed (remote files, other databases' tables,
   frames, streams, LazyFrames, Arrow datasets, views in doubt).
2. ADR 0076's and ADR 0100's amended lines point at ADR 0101 and say what
   changed, nothing more.
3. Every link to the research page, the spec and the plans resolves after
   the moves.
4. `GLOSSARY.md`'s new terms match the names in the code (`write count`,
   `memory of signs`).
5. Tomas's three rulings of 2026-12-16 are quoted where they decide a rule.

---

### Task 1: ADR 0101 and the ADRs it amends

**Files:**

- Create: `docs/adr/0101-knowing-that-data-changed.md`
- Modify: `docs/adr/index.md`, `docs/adr/0100-g2-the-session-and-inputs.md`
  (its data key's section: "amended by ADR 0101"),
  `docs/adr/0076-the-learning-store-and-its-keys.md` (its table: Polars and
  Arrow are not immutable, and a DuckDB table is not known by name and row
  count; both "corrected by ADR 0101")

- [x] **Step 1:** Write the ADR in the form of ADR 0100: the rule ("the
  cheapest question first, the hash only when in doubt, never a stale
  answer"), one row a kind (A1 to A4, B1 to B3, C1 to C5, D1, D2, E1) with
  its sign, why it is exact, its doubt and the test that shows it; the
  write count's form (T1) and the identity (T3); the rulings of 2026-12-16
  with their words; the later parts of the spec's §7.
- [x] **Step 2:** `just fmt local all`, `just check local links`; commit
  `docs: ADR 0101, how sqlearn knows that data changed (#115)`.

### Task 2: The glossary and the inventory

**Files:**

- Modify: `GLOSSARY.md` (**data key** amended; **write count** and **memory
  of signs** added), `docs/architecture/engine-inventory.md` (its data-key
  line)

- [x] **Step 1:** Edit; `just check local all`; commit `docs: the write
  count and the memory of signs in the glossary (#115)`.

### Task 3: Archive, and close the work

**Files:**

- Move: `docs/questions/change-detection-metadata.md` → `archived/`,
  `docs/specs/change-detection.md` → `archived/`, the index plan and parts 1
  to 6 → `docs/plans/archived/`
- Modify: every live link to them (`git grep -n` each name), `HANDOFF.md`,
  `CLAUDE.md`'s line on the library breadth

- [x] **Step 1:** Move and fix links; `just check local links` and `just
  check local all`; expected: pass.
- [ ] **Step 2:** Comment on #115 with what was built, the ADR, and the
  later parts, then close it (github-pm skill); commit `docs: #115 done,
  its documents archived (#115)`. A push on Tomas's word.
