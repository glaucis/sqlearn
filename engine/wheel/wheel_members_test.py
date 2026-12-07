"""The wheel holds the site folder and its dist-info, and nothing else.

//engine/wheel:wheel_members_test: every file of the site folder
(engine/bazel/site.bzl), byte for byte, the binary among them equal to the
module Bazel links (//engine/module:_duckdb, _duckdb.abi3.so: the wheel strips
nothing), and the six files of its dist-info: METADATA, WHEEL, RECORD and
the three licences, which METADATA's `License-File` lines name, one each.

    wheel_members_test.py <the wheel> <the site folder> <the binary>
"""

import sys
import zipfile
from pathlib import Path

BINARY = "_duckdb.abi3.so"
"""The one binary, at the wheel's root."""

ADDED = (
    "WHEEL",
    "licenses/LICENSE",
    "licenses/NOTICE",
    "licenses/THIRD_PARTY.md",
    "RECORD",
)
"""What the wheel adds to the site's dist-info, which holds METADATA."""


def main(wheel: str, site: str, binary: str) -> int:
    """Return 0 when every check passes, 1 when one fails, each said."""
    failures = []
    folder = Path(site)
    files = {
        p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()
    }
    infos = sorted(
        {m.split("/")[0] for m in files if m.split("/")[0].endswith(".dist-info")}
    )
    with zipfile.ZipFile(wheel) as archive:
        members = {m: archive.read(m) for m in archive.namelist()}

    expected = set(files) | {f"{info}/{name}" for info in infos for name in ADDED}
    if len(infos) != 1 or set(members) != expected:
        failures.append(
            "Not so: the wheel holds the site's files and the six of its "
            "dist-info alone "
            f"(dist-info folders: {infos}; missing: {sorted(expected - set(members))}; "
            f"more: {sorted(set(members) - expected)})\n"
            "Fix: pack every file of the site and WHEEL, licenses/ and RECORD alone "
            "(engine/bazel/wheel.py)"
        )
    changed = [
        m
        for m, path in files.items()
        if members.get(m) not in (None, path.read_bytes())
    ]
    if changed:
        failures.append(
            "Not so: the wheel's members are the site's bytes "
            f"(they differ: {changed})\n"
            "Fix: pack each file as it is (engine/bazel/wheel.py)"
        )
    if members.get(BINARY) != Path(binary).read_bytes():
        failures.append(
            f"Not so: the wheel's {BINARY} is the module's bytes, byte for byte\n"
            "Fix: the wheel strips nothing: the module's link does "
            "(engine/bazel/module.bzl)"
        )
    for info in infos:
        metadata = members.get(f"{info}/METADATA", b"").decode()
        named = sorted(
            line.partition(":")[2].strip()
            for line in metadata.splitlines()
            if line.startswith("License-File:")
        )
        held = sorted(
            m.removeprefix(f"{info}/licenses/")
            for m in members
            if m.startswith(f"{info}/licenses/")
        )
        if named != held:
            failures.append(
                "Not so: METADATA's License-File lines name the wheel's "
                f"licenses/ members (named: {named}; held: {held})\n"
                "Fix: write a License-File line for each licence the wheel "
                "packs (engine/bazel/metadata.py, engine/bazel/wheel.py)"
            )
    for failure in failures:
        print(failure, file=sys.stderr)  # noqa: T201
    if not failures:
        said = f"{len(members)} members: the site's {len(files)} and {len(ADDED)} more"
        print(said)  # noqa: T201
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
