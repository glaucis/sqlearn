---
type: architecture
tags: [api-design, naming, checklist, public-api, steps, learned, review]
summary: "The checklist for anyone adding a public name to sqlearn: one rule per line, each linked to its ADR and marked as checked by tests/engine/test_api_rules.py or left for the reviewer."
related: [docs/adr/0102-the-apis-names.md, docs/adr/0013-learn-apply-train-predict.md, docs/adr/0034-a-grouped-api.md, docs/adr/0046-sqlearn-warns-the-user-chooses.md, docs/adr/0010-british-prose-american-identifiers.md, docs/adr/0035-names-of-generated-columns.md, docs/adr/0070-sqlearn-is-rewritten-in-cpp.md, tests/public_api.py, tests/public_api.txt]
qmd: {metadata: {type: architecture, tags: [api-design, naming, checklist, public-api, steps, learned, review], archived: false}}
mdindex: [qmd=3b62ba]
---
# The API's rules

A checklist for anyone adding or changing a public name. Each rule is linked to
the ADR that decided it ([ADR 0102](../adr/0102-the-apis-names.md) gathers the
step names), and is marked **checked** when
`tests/engine/test_api_rules.py` decides it over the walk that writes
`tests/public_api.txt` (`tests/public_api.py`, `names()` and `broken()`), or
**for the reviewer** when only a person can.

| Rule | Where decided | Decided by |
|---|---|---|
| One verb per action, and only four: `learn`, `apply` for steps, `train`, `predict` for models. A step has no `fit`, `transform`, `fit_transform` or `learn_apply`. | [ADR 0013](../adr/0013-learn-apply-train-predict.md), [0102](../adr/0102-the-apis-names.md) | checked: no scikit-learn verb on a step |
| Settings are on the object under their own names; what a step learned is under `.learned`, never an attribute ending in `_`. Every step has `.learned` (empty when it learns nothing). | [ADR 0102](../adr/0102-the-apis-names.md) | checked (`.learned` present); settings for the reviewer |
| A user's own step defines `to_learn`, `to_apply` and `after_learn`, never `learn` or `apply`. | [ADR 0102](../adr/0102-the-apis-names.md), [0075](../adr/0075-the-contract-of-a-users-own-step.md) | the guard, when the class is made |
| No public name starts or ends in `_` (Python's `__dunder__` names are its own). | [ADR 0102](../adr/0102-the-apis-names.md) | checked |
| Names live in groups, `sq.<group>.<name>`. | [ADR 0034](../adr/0034-a-grouped-api.md), [0039](../adr/0039-the-search-names-as-groups.md) | for the reviewer |
| Errors and warnings say what happened, `Why:` and `Fix:`; sqlearn warns and the user chooses. | [ADR 0046](../adr/0046-sqlearn-warns-the-user-chooses.md) | for the reviewer |
| American spelling in names, British in prose. | [ADR 0010](../adr/0010-british-prose-american-identifiers.md) | for the reviewer (the spelling check reads prose) |
| Generated columns are named as ADR 0035 says. | [ADR 0035](../adr/0035-names-of-generated-columns.md) | for the reviewer |
| Every public name or change is recorded in `tests/public_api.txt`, in the commit that makes it. | [ADR 0070](../adr/0070-sqlearn-is-rewritten-in-cpp.md) | checked (`test_the_public_api_is_the_recorded_one`) |
| Each public name's docstring is its page on the site. | [ADR 0070](../adr/0070-sqlearn-is-rewritten-in-cpp.md) | for the reviewer |

The step rules apply to `sq.Step` and its subclasses once the package has
them; until then the check skips them. A group's instance (`sq.scale`) is
walked for its public methods, each a name under these rules.
