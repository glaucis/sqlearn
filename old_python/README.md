---
type: note
tags: [legacy, python, migration, cpp-rewrite, archive]
summary: README for the frozen old Python sqlearn library kept as reference while sqlearn is rebuilt in C++; nothing is run and pieces are deleted as replacements land.
related: [old_python/src/sqlearn, old_python/tests, old_python/validation, old_python/devdata, old_python/docs, docs/adr/0073-the-old-python-moves-to-old-python.md]
mdindex: [type=edb465, tags=a3325d, summary=5d5378]
---
# The old Python

The frozen Python library and everything that tested, validated or
documented it: its code (`src/sqlearn/`), its tests (`tests/`), the
validation runners (`validation/`), the development data (`devdata/`), the
examples and the API docs (`docs/`). Each tree keeps the path it had at the
root. sqlearn is being rebuilt from scratch in C++, and this is kept only as
reference while that happens: nothing here is run, imported or checked, and
each piece is deleted when what replaces it lands.
