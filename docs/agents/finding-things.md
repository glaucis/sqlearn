---
type: guide
tags: [codegraph, qmd, search, tooling, agents, documentation, grep]
summary: "Guide for agents on choosing between CodeGraph, qmd and grep to find code, docs and exact text in sqlearn, including query construction, filtering, freshness and search-quality benchmarks."
related: [docs/agents/qmd-bench.json, codegraph.json]
mdindex: [type=83ca68, tags=1588e3, summary=379f7f, related=896e96, qmd=ad7871]
qmd: {metadata: {type: guide, tags: [codegraph, qmd, search, tooling, agents, documentation, grep], archived: false}}
---
# Finding things: CodeGraph, qmd and grep

Three tools find things in sqlearn, each best at one kind of question. Pick by
what you want:

| You want                                                       | Use                                                            |
| -------------------------------------------------------------- | -------------------------------------------------------------- |
| How code works, where a symbol is, who calls it, what a change touches | CodeGraph: `codegraph_explore`                         |
| Why something is so, what was decided, where a rule or design is written | qmd: `query` on the collection `sqlearn`             |
| Text you know exactly: an error message, a flag, a file name   | grep or Glob                                                   |
| A doc whose path you know (an ADR by number, a plan HANDOFF names) | Read it                                                    |
| DuckDB's or another submodule's code                            | grep its tree; DuckDB's API is under `engine/duckdb-python/external/duckdb/src/include/duckdb/` |
| DuckDB's user documentation                                     | the `duckdb-skills:duckdb-docs` skill                          |
| Another library's API                                           | context7                                                       |

## CodeGraph, for code

A graph of every symbol and call in sqlearn's own code, in `.codegraph/`:
the C++ (`engine/src`, `engine/extension`, `engine/tests`, `engine/fuzz`,
`engine/bench`), the Python (`src/`, `tests/`, `validation/`) and the Bazel
files. `codegraph.json` keeps out `old_python/` (its classes share names with
the new code and gave wrong links) and every submodule. DuckDB was tried in
the same graph on 2026-12-16, ranked below sqlearn's code: its twenty-fold
more symbols still pushed sqlearn's own files out of the answers to plain
questions, so it stays out.

- **Ask with names.** It matches words in symbol and file names, not meaning:
  `sqlearn_gram GramState` finds the aggregate; a plain question works where
  the names carry its words (`set_config memory budget session`).
- **One call usually answers.** The source it returns is current and
  line-numbered: read it as you would a file. The Edit tool still wants the
  file Read first.
- **From the shell or a subagent:** `codegraph explore "<question>"` prints
  the same answer.
- **Fresh by itself:** a file watcher re-indexes a changed, moved or deleted
  file within seconds, and a session's first call catches up on changes made
  while none ran. After an edit to `codegraph.json`, run `codegraph index`.

## qmd, for docs

The collection `sqlearn` holds the root's Markdown, `docs/` and `old_python/`
(the pattern is `qmd_pattern` in `.mdindex/config.json`). mdindex tags each doc
with `type`, `tags`, `summary`, `related` and a `qmd:` line repeating type and
tags with `archived`: true for an `archived/` folder and for `old_python/`
(history, never a rule). Each folder carries a context, returned with its
results, saying what the folder holds.

Write the query yourself; it beats qmd's own expansion. With the MCP `query`
tool:

```json
{
  "collections": ["sqlearn"],
  "intent": "Why the library is rewritten in C++ group by group, not the build's move to Bazel.",
  "searches": [
    { "type": "lex", "query": "rewrite C++ group \"from scratch\"" },
    { "type": "vec", "query": "why is sqlearn rewritten in C++ rather than ported under its Python tests" }
  ],
  "filter": { "field": "archived", "operator": "eq", "value": false }
}
```

- **`intent`** names what you want and the nearby thing to avoid.
- **`lex` first** (it weighs double): the exact terms the doc would hold,
  such as `sqlearn_*` names, settings, tool names, `"quoted phrases"`, and
  `-word` to exclude.
- **`vec`**: the question in the docs' own words; add a `hyde` passage, the
  answer as the doc would write it, for a subtle question.
- **`filter`**: `archived` false leaves history out; drop it when you want how a
  decision changed. Narrow by type with an `and` group:
  `{"operator":"and","operands":[{"field":"archived","operator":"eq","value":false},{"field":"type","operator":"eq","value":"adr"}]}`.
  The types: `adr`, `spec`, `architecture`, `guide`, `bug`, `idea`, `question`,
  `task`, `note`; the `metadata` tool lists what is indexed.
- **Results are leads.** Read the doc with `get` (`path:line:count` for a
  slice) before you rely on it.
- **From the shell:**
  `qmd query $'intent: …\nlex: …\nvec: …' -c sqlearn --filter '{"field":"archived","operator":"eq","value":false}'`;
  `qmd search "<words>" -c sqlearn` is keywords alone, instant.

It stays current by mdindex's hooks: a doc Claude writes is queued and
tagged when the turn ends, and each session's start tags what changed by
hand, moved or was deleted. `mdindex status` counts what is untagged;
`mdindex sync` runs it now.

Search quality is measured by
`qmd bench docs/agents/qmd-bench.json -c sqlearn` (about ten minutes): each
question twice, as an agent would type it and as written above. `qmd bench`
cannot filter, so the filter is measured by running the structured questions
through `qmd query --filter`. On 2026-12-16, after the re-tag, the answer was
in the top three for 50% of plain questions (MRR 0.43), 64% of structured ones
(0.65) and 86% of structured, filtered ones (0.85): the filter does most of the
work, since history outnumbers current docs (209 to 148) and an archived plan
often outranks the ADR it led to. When a search misses a doc it should find,
add that question to the bench.

## In a subagent's brief

A subagent sees neither tool's own guidance. Put this in its brief:

> Find code with `codegraph_explore` (or `codegraph explore "<question>"`),
> naming the symbols. Find docs with qmd's `query` on the collection
> `sqlearn`, with `intent`, a `lex` and a `vec` search, and the filter
> `archived` false. Grep only for text you know exactly.
