"""Write sqlearn's METADATA from pyproject.toml and the README (sq_site).

Run by sq_site (engine/bazel/site.bzl) as:

    metadata.py <pyproject.toml> <README.md> <version> <out>

The fields are today's wheel's (scikit-build-core's), in its order: the
Metadata-Version 2.4, Name, Version, Summary, Author-Email, License-Expression,
one License-File a file, one Classifier a line, Requires-Python, one
Requires-Dist a dependency, Description-Content-Type text/markdown, a blank
line, then the README as it is. `[project]` is read whole: a key this writer
does not carry into METADATA fails it, with a `Fix:` line, so a new field of
pyproject.toml is never dropped unseen.
"""

import sys
import tomllib
from pathlib import Path

WRITTEN = (
    "authors",
    "classifiers",
    "dependencies",
    "description",
    "dynamic",
    "license",
    "license-files",
    "name",
    "readme",
    "requires-python",
)
"""The keys of `[project]` this writer carries into METADATA."""

FIX = (
    "Fix: write the field in engine/bazel/metadata.py, as the PyPA's core metadata says"
)


def _authors(authors: list[dict[str, str]]) -> list[str]:
    """Return the Author-Email lines of `authors`, each name and email."""
    if not authors:
        return []
    for author in authors:
        if set(author) != {"name", "email"}:
            sys.exit(
                f"An author of [project] is {author}, not a name and an email.\n{FIX}"
            )
        # Author-Email is one list of "name <email>", split on commas.
        if any(c in author["name"] for c in ",<>"):
            sys.exit(
                f"The author name {author['name']!r} holds a comma or an angle "
                f"bracket, which Author-Email cannot carry.\n{FIX}"
            )
    said = ", ".join(f"{a['name']} <{a['email']}>" for a in authors)
    return [f"Author-Email: {said}"]


def metadata(project: dict, readme: str, version: str) -> str:
    """Return the METADATA of `project` at `version`, `readme` its body."""
    unknown = sorted(set(project) - set(WRITTEN))
    if unknown:
        sys.exit(
            f"[project] has {', '.join(unknown)}, which METADATA does not carry.\n{FIX}"
        )
    if project.get("dynamic") != ["version"]:
        sys.exit(
            f'[project]\'s dynamic is {project.get("dynamic")}, not ["version"].\n{FIX}'
        )
    if not isinstance(project.get("license"), str):
        sys.exit(
            f"[project]'s license is {project.get('license')!r}, not an SPDX "
            f"expression.\n{FIX}"
        )
    if project.get("readme") != "README.md":
        sys.exit(
            f"[project]'s readme is {project.get('readme')!r}, not 'README.md'.\n{FIX}"
        )
    for name in project.get("license-files", []):
        if any(c in name for c in "*?[]"):
            sys.exit(
                f"[project]'s license-files has the pattern {name!r}: "
                f"each is a file.\n{FIX}"
            )
    lines = [
        "Metadata-Version: 2.4",
        f"Name: {project['name']}",
        f"Version: {version}",
        f"Summary: {project['description']}",
        *_authors(project.get("authors", [])),
        f"License-Expression: {project['license']}",
        *(f"License-File: {name}" for name in project.get("license-files", [])),
        *(f"Classifier: {line}" for line in project.get("classifiers", [])),
        f"Requires-Python: {project['requires-python']}",
        *(f"Requires-Dist: {line}" for line in project.get("dependencies", [])),
        "Description-Content-Type: text/markdown",
    ]
    for line in lines:
        if "\n" in line or "\r" in line:
            sys.exit(f"The field {line!r} holds a line break.\n{FIX}")
    return "\n".join(lines) + "\n\n" + readme


def main(argv: list[str]) -> int:
    """Write the METADATA; return 0."""
    if len(argv) != 4:
        sys.exit("Fix: run as metadata.py <pyproject.toml> <README.md> <version> <out>")
    pyproject, readme, version, out = argv
    project = tomllib.loads(Path(pyproject).read_text(encoding="utf-8"))["project"]
    text = metadata(project, Path(readme).read_text(encoding="utf-8"), version)
    Path(out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
