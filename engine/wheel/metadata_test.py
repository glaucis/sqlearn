"""The site folder's METADATA says pyproject.toml's [project] and the README.

//engine/wheel:metadata_test reads the METADATA sq_site writes
(engine/bazel/metadata.py) as an installer does, and finds each field of
`[project]` in it, today's wheel's name for it, and the README as its body.
It has no Requires-Dist: sqlearn requires no package (ADR 0104).

    metadata_test.py <the site folder> <pyproject.toml> <README.md>
"""

import email
import sys
import tomllib
from pathlib import Path


def main(site: str, pyproject: str, readme: str) -> int:
    """Return 0 when every field is there, 1 otherwise, each said."""
    project = tomllib.loads(Path(pyproject).read_text(encoding="utf-8"))["project"]
    infos = sorted(Path(site).glob("sqlearn-*.dist-info"))
    if len(infos) != 1:
        said = f"Not so: the site holds one sqlearn dist-info (it holds {infos})"
        print(said, file=sys.stderr)  # noqa: T201
        return 1
    version = infos[0].name.removeprefix("sqlearn-").removesuffix(".dist-info")
    message = email.message_from_string(
        (infos[0] / "METADATA").read_text(encoding="utf-8")
    )
    authors = ", ".join(f"{a['name']} <{a['email']}>" for a in project["authors"])
    expected = [
        ("Metadata-Version", ["2.4"]),
        ("Name", [project["name"]]),
        ("Version", [version]),
        ("Summary", [project["description"]]),
        ("Author-Email", [authors]),
        ("License-Expression", [project["license"]]),
        ("License-File", project["license-files"]),
        ("Classifier", project["classifiers"]),
        ("Requires-Python", [project["requires-python"]]),
        ("Description-Content-Type", ["text/markdown"]),
    ]
    failures = [
        f"Not so: METADATA's {field} is {values} (it is {message.get_all(field)})"
        for field, values in expected
        if message.get_all(field) != values
    ]
    required = message.get_all("Requires-Dist")
    if required is not None:
        failures.append(
            f"Not so: the wheel requires no package, ADR 0104 (it requires "
            f"{required}: [project] dependencies must be empty)"
        )
    order = [field for field, _ in expected]
    fields = message.keys()
    said = [field for field in fields if field in order]
    if list(dict.fromkeys(said)) != order or len(fields) != len(said):
        failures.append(
            f"Not so: METADATA's fields are {order}, in that order (they are {fields})"
        )
    if message.get_payload() != Path(readme).read_text(encoding="utf-8"):
        failures.append("Not so: METADATA's body is the README as it is")
    for failure in failures:
        fix = "Fix: write it from pyproject.toml (engine/bazel/metadata.py)"
        print(f"{failure}\n{fix}", file=sys.stderr)  # noqa: T201
    if not failures:
        print(f"METADATA holds {', '.join(order)} and the README")  # noqa: T201
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
