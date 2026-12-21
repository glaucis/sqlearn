---
type: adr
tags: [native-engine, hand-over, models, numpy, dependencies, packaging, licensing]
summary: "ADR 0104, G4's decisions on the hand-overs, incomplete until G4's Part 3: so far one, that sqlearn requires no package at all, numpy included; numpy is used only when the user asks for a form made with it."
related: [docs/specs/native-engine-g4-hand-overs.md, docs/adr/archived/0057-numpy-is-a-runtime-dependency.md, docs/adr/0005-runtime-dependencies.md, docs/adr/0061-sqlearn-ships-its-own-duckdb-build.md, docs/adr/0066-permissive-licences-never-copyleft.md, docs/adr/0089-the-linear-algebra-functions.md, docs/adr/0017-models-from-other-libraries.md]
qmd: {metadata: {type: adr, tags: [native-engine, hand-over, models, numpy, dependencies, packaging, licensing], archived: false}}
mdindex: [qmd=10633f]
---
# 0104: G4, the hand-overs in C++

Status: accepted (2026-12-21), **incomplete**: it holds one of G4's decisions,
that sqlearn requires no package. Part 3 of
[G4's plan](../plans/2026-12-21-native-engine-g4.md) adds the others; until
then they are in the
[spec](../specs/native-engine-g4-hand-overs.md) alone. Decided by Tomas on
2026-12-21 (his words below). Replaces
[ADR 0057](archived/0057-numpy-is-a-runtime-dependency.md) (numpy is a runtime
dependency). Amends [ADR 0005](0005-runtime-dependencies.md),
[ADR 0061](0061-sqlearn-ships-its-own-duckdb-build.md) and
[ADR 0066](0066-permissive-licences-never-copyleft.md). Issue
[#82](https://github.com/glaucis/sqlearn/issues/82).

## Context

ADR 0057 made numpy a runtime dependency because Python solved the small
matrices PCA learns from. The engine's C++ solves them now
([ADR 0089](0089-the-linear-algebra-functions.md)), so nothing sqlearn computes
uses numpy. It stayed required only for what is handed to outside models, a
question left to this group.

Tomas, on numpy staying required: "Why we need numpy? I believe this is why we
make all in c++?". Then, once told that the outside model needs it and not
sqlearn: "Then yes. As we do not make model's ourselves yet. And they require
numpy or any other format. It can be installed".

## Decision

**sqlearn requires no package.** `[project] dependencies` is empty, and the
wheel's metadata has no `Requires-Dist`. DuckDB is inside the wheel (ADR 0061).

- **numpy is used only when the user asks for a form made with it**: a model
  handed numpy (`feed="numpy"`, the default, and `feed="stream"`), or
  `out="numpy"` on `apply`. Without it they are refused before anything runs,
  with the command that installs it: `uv add numpy`. pandas, Polars and pyarrow
  are already so; that pandas needs numpy itself is its own requirement.
- **Nothing else needs it**: importing sqlearn, learning, applying and writing
  a file work with none of the four installed.
- **numpy stays in the `test` and `docs` groups**, which are never published.
- **duckdb-python is still built with numpy's C headers.** They are compiled
  into the wheel, so their row stays in `THIRD_PARTY.md`: they are BSD-3-Clause,
  one of ADR 0066's licences.
- **ADR 0066's allowance of 0BSD and CC0-1.0 ends.** It was for the numpy
  package alone, until numpy left the runtime; `validation/_licences.py` reads
  numpy's declared licence no longer.
- ADR 0005's rule holds for any package added later: a written reason beside it
  in `pyproject.toml`, and a permissive licence.

Considered: numpy kept as a dependency, so that the default hand-over always
works. Refused: a user of sqlearn's steps alone would install a package sqlearn
never uses, and a model library that takes numpy brings it.

## Consequences

- `uv add sqlearn` installs one package.
- A model that works on numpy without requiring it is refused until the user
  installs numpy; the message says how.
- Three checks hold the rule: `tests/library/test_no_packages.py` runs sqlearn
  with the four packages blocked; `//engine/wheel:metadata_test` refuses a
  `Requires-Dist`; and the wheel's checks (`validation/_wheel.py`) install it
  with no other package beside it.
