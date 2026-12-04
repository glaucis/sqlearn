"""Pack the site folder into sqlearn's wheel (sq_wheel, engine/bazel/wheel.bzl).

Run as:

    wheel.py --site <folder> --version <version> --tag <python-abi-platform>
        --licence <file> [--licence <file> ...] --out <wheel>

The wheel holds every file of the site folder (engine/bazel/site.bzl), whose
one `sqlearn-<version>.dist-info` holds METADATA alone, and adds to that
folder `WHEEL`, `licenses/<each licence's name>` and `RECORD`, last. The
entries are sorted (RECORD after them), dated 1980-01-01 00:00:00, mode 0644
(0755 for the binary, `_duckdb.abi3.so`), deflated: the same inputs give the
same bytes.
"""

import argparse
import base64
import hashlib
import sys
import zipfile
from pathlib import Path

DATE = (1980, 1, 1, 0, 0, 0)
"""Every entry's date: the earliest a zip holds."""

BINARY = "_duckdb.abi3.so"
"""The one binary, the wheel's only entry with the mode 0755."""

GENERATOR = "sqlearn (engine/bazel/wheel.py)"
"""The WHEEL file's Generator."""


def _hash(data: bytes) -> str:
    """Return RECORD's hash of `data`: sha256, urlsafe base64, no padding."""
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def _refuse(said: str, fix: str) -> None:
    """Stop the pack with what is wrong and how to fix it."""
    sys.exit(f"{said}\nFix: {fix}")


def members(
    site: Path, version: str, tag: str, licences: list[Path]
) -> dict[str, bytes]:
    """Return the wheel's members but RECORD, each path and its bytes, sorted.

    It stops, with a `Fix:` line, on a site whose one dist-info is not
    `sqlearn-<version>.dist-info` holding METADATA alone, on two licences of
    one name, and on a site without the binary.
    """
    info = f"sqlearn-{version}.dist-info"
    infos = sorted(p.name for p in site.iterdir() if p.name.endswith(".dist-info"))
    if infos != [info]:
        _refuse(
            f"The site folder {site} holds {infos}, not the one {info}.",
            "give sq_wheel the site whose version it is "
            "(SqSiteInfo, engine/bazel/site.bzl)",
        )
    found = {
        path.relative_to(site).as_posix(): path.read_bytes()
        for path in site.rglob("*")
        if path.is_file()
    }
    in_info = sorted(m for m in found if m.startswith(f"{info}/"))
    if in_info != [f"{info}/METADATA"]:
        _refuse(
            f"{info} of the site holds {in_info}, not METADATA alone.",
            "the site writes METADATA alone (sq_site); the wheel writes the rest",
        )
    found[f"{info}/WHEEL"] = (
        "Wheel-Version: 1.0\n"
        f"Generator: {GENERATOR}\n"
        "Root-Is-Purelib: false\n"
        f"Tag: {tag}\n"
    ).encode()
    for licence in licences:
        place = f"{info}/licenses/{licence.name}"
        if place in found:
            _refuse(
                f"Two licences are named {licence.name}.",
                "give each licence a name of its own",
            )
        found[place] = licence.read_bytes()
    if BINARY not in found:
        _refuse(
            f"The site folder holds no {BINARY}.", "give sq_wheel the site of sq_site"
        )
    return dict(sorted(found.items()))


def pack(found: dict[str, bytes], record: str, out: Path) -> None:
    """Write `found` and its RECORD, named `record`, into the wheel `out`."""
    lines = [f"{name},{_hash(data)},{len(data)}" for name, data in found.items()]
    lines.append(f"{record},,")
    entries = [*found.items(), (record, "".join(f"{x}\n" for x in lines).encode())]
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            entry = zipfile.ZipInfo(name, date_time=DATE)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            mode = 0o755 if name == BINARY else 0o644
            entry.external_attr = (0o100000 | mode) << 16
            archive.writestr(entry, data)


def main(argv: list[str]) -> int:
    """Pack the wheel; return 0."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--licence", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args(argv)
    found = members(arguments.site, arguments.version, arguments.tag, arguments.licence)
    record = f"sqlearn-{arguments.version}.dist-info/RECORD"
    pack(found, record, arguments.out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
