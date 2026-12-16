---
type: note
tags: [legacy, python, migration, cpp, archive, sqlearn]
summary: "Explains that old_python/ holds the frozen Python sqlearn library and its tests, validation, data, examples and docs, kept only as reference while the project is rebuilt in C++."
related: [old_python/src/sqlearn, old_python/tests, old_python/validation, old_python/devdata, old_python/docs, docs/adr/0073-the-old-python-moves-to-old-python.md]
mdindex: [type=edb465, tags=510120, summary=7255be, related=c774d3, qmd=725b3c]
qmd: {metadata: {type: note, tags: [legacy, python, migration, cpp, archive, sqlearn], archived: true}}
---
# The old Python

The frozen Python library and everything that tested, validated or
documented it: its code (`src/sqlearn/`), its tests (`tests/`), the
validation runners (`validation/`), the development data (`devdata/`), the
examples and the API docs (`docs/`). Each tree keeps the path it had at the
root. sqlearn is being rebuilt from scratch in C++, and this is kept only as
reference while that happens: nothing here is run, imported or checked, and
each piece is deleted when what replaces it lands.
