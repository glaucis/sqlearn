---
type: adr
tags: [api-design, naming, steps, learned, to-learn, to-apply, after-learn, scikit-learn, g3]
summary: "ADR 0102 decides the API's names for steps: learn, apply and learned for users, to_learn, to_apply and after_learn for step writers, .learned in place of scikit-learn's trailing underscore, a guard on learn and apply, and a rules page with a check."
related: [docs/adr/0003-scikit-learn-style-api.md, docs/adr/0013-learn-apply-train-predict.md, docs/adr/0075-the-contract-of-a-users-own-step.md, docs/specs/archived/native-engine-g3-steps.md, docs/architecture/api.md]
qmd: {metadata: {type: adr, tags: [api-design, naming, steps, learned, to-learn, to-apply, after-learn, scikit-learn, g3], archived: false}}
mdindex: [qmd=323870]
---
# 0102: The API's names

Status: accepted (2026-12-17). Tomas, 2026-12-17: "i like it" (the two kinds of
user and the words); "i like it" (the guard); "so later if we add more api names
and etc, all would be following same principles?"; "yes i like it all". Amends
[ADR 0003](0003-scikit-learn-style-api.md) and
[ADR 0013](0013-learn-apply-train-predict.md) (learned state: `.learned`, not
attributes ending in `_`) and
[ADR 0075](0075-the-contract-of-a-users-own-step.md) (the method names of a
user's own step). The spec:
[native-engine-g3-steps.md](../specs/archived/native-engine-g3-steps.md), §4.1,
§4.2 and §4.7.

## Context

G3 gives sqlearn its steps (#82). Two things named the same would collide:
ADR 0075's `learn(self, x)` and `apply(self, x, learned)` on a user's step
mean "what to compute for one column", while `learn` and `apply` on data mean
the actions. And scikit-learn keeps what a step learned in attributes ending
in `_` (`center_`), which cannot sit beside a setting of the same name: the
scaler's `center` (whether to centre) and the learned centre, the imputer's
`value`. ADR 0003 asks for scikit-learn's conventions; this is a departure,
so it has its own record.

## Decision

- **Two kinds of user.** Someone using steps has three words: `learn`,
  `apply`, `learned`. Someone writing a step has also `to_learn` and
  `to_apply`, once, when making it.
- **`step.learn(data)`** computes the values from data and returns the step,
  so calls chain. **`step.apply(data, out=None)`** uses them. **`step.learned`**
  is the values themselves: `scaler.learned.center` gathers one value over
  every column as a dict keyed by column, `scaler.learned["age"].center` is
  the value of one.
- **`.learned` in place of the trailing underscore.** Settings stay on the
  step under their own names (`scaler.center` is the setting, never the
  learned value), so a setting and a learned value may share a name. There
  are no `center_` aliases: two ways to say one thing are what confuse.
- **A user's own step** defines `to_learn(self, x)` (a mapping of learned name
  to an aggregate expression over one column) and `to_apply(self, x, learned)`
  (an expression, a mapping of labels, or pairs: ADR 0075, 0035), renamed from
  ADR 0075's `learn` and `apply`; the hook called once after learning,
  ADR 0075's `learned(values)`, is **`after_learn(self, learned)`**. The rest
  of ADR 0075's contract keeps its meaning.
- **The guard.** A subclass of `sq.Step` defining `learn` or `apply` is
  refused when the class is made, not when it runs, with a `StepError`: "Why:
  inside a step, what to learn is to_learn, and how to apply it is to_apply.
  Fix: rename learn to to_learn."
- **A step that learns nothing applies straight away** (Tomas: "if step has
  nothing to learn it can go straight to apply"): without `to_learn`, `apply`
  needs no `learn`, and `.learned` is empty, not refused.
- **No `learn_apply`** (scikit-learn's `fit_transform`):
  `step.learn(t).apply(t)` is one line, and fewer names are easier to learn.
- **The same principles for every later name.** The rules page
  [api.md](../architecture/api.md) is the checklist for anyone adding a public
  name, each rule linked to its ADR; the rules a test can decide are checked
  by `tests/engine/test_api_rules.py` over the walk that writes
  `tests/public_api.txt`, and the others stay for the reviewer.

## Consequences

- A learned value is read as `step.learned...` everywhere, and the API
  reference documents it once.
- A scikit-learn user finds `learn`, `apply` and `learned` where `fit`,
  `transform` and `center_` are: ADR 0013's departure, one word further.
- A user's step written with ADR 0075's `learn` and `apply` names is refused
  at class creation, naming the rename: the guard is the migration.
- A later group adding a hook (`uses_target`, `to_apply_row`, the Gram hooks)
  follows the rules page.
