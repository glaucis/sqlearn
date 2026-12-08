"""The licence check (``just build local package``): THIRD_PARTY.md against the
wheel's build, ADR 0066's licences, and numpy's declared licence."""

import hashlib
import json
import sys
from importlib import metadata
from pathlib import Path

import pytest

from validation import _licences

REPO = Path(__file__).resolve().parents[2]

BUILD = Path("build") / sys.implementation.cache_tag
"""The scratch repository's build of the wheel, as CMake's wheel build
names it (``build/<cache tag>``), holding its compile database."""

HEADER = """# Third-party code

## Compiled into the wheel

| Library | Version | Licence | Licence text | Compiled from | Licence text's SHA-256 |
| --- | --- | --- | --- | --- | --- |
"""

LICENCE = "licence\n"
"""The scratch repository's LICENSE, every row's licence text by default."""

PINNED = hashlib.sha256(LICENCE.encode()).hexdigest()
"""Its SHA-256, each row's digest by default."""


def row(name, spdx, paths, text="LICENSE", digest=PINNED):
    """One table row of THIRD_PARTY.md's shipped table."""
    cells = " ".join(f"`{p}`" for p in paths)
    return f"| {name} | 1.0 | {spdx} | [LICENSE]({text}) | {cells} | {digest} |\n"


def scratch(tmp_path, rows, compiled, includes=(), notice=None):
    """A scratch repository: THIRD_PARTY.md of `rows`, NOTICE, a licence
    file, and a build whose compile database compiles `compiled` with the
    include directories `includes` (made, so they exist)."""
    repo = tmp_path / "repo"
    build = repo / BUILD
    build.mkdir(parents=True)
    (repo / "LICENSE").write_text(LICENCE)
    (repo / "THIRD_PARTY.md").write_text(
        HEADER + "".join(rows) + "\n## Development only\n"
    )
    names = [r.split("|")[1].strip() for r in rows]
    if notice is None:
        notice = "".join(f"## {n}\n\ntext\n\n" for n in names)
    (repo / "NOTICE").write_text(notice)
    for include in includes:
        (repo / include).mkdir(parents=True, exist_ok=True)
    flags = " ".join(f"-I{repo / i}" for i in includes)
    entries = [
        {
            "directory": str(build),
            "command": f"c++ {flags} -c {repo / f}",
            "file": str(repo / f),
        }
        for f in compiled
    ]
    (build / "compile_commands.json").write_text(json.dumps(entries))
    write_link(build, ["duckdb-python/libduckdb_static.a"])
    write_map(repo)
    return repo


def write_link(build, inputs, objects=("duckdb-python/x.cpp.o",)):
    """Write build.ninja with _duckdb's link statement: `objects` as its
    explicit inputs, `inputs` as its LINK_LIBRARIES."""
    (build / "build.ninja").write_text(
        "rule CXX_MODULE_LIBRARY_LINKER___duckdb_Release\n"
        "  command = c++ $in -o $out $LINK_LIBRARIES\n\n"
        "build duckdb-python/_duckdb.abi3.so: "
        "CXX_MODULE_LIBRARY_LINKER___duckdb_Release "
        + " ".join(objects)
        + " | duckdb-python/libduckdb_static.a || duckdb-python/other\n"
        "  LINK_LIBRARIES = " + "  ".join(inputs) + "\n"
        "  TARGET_FILE = duckdb-python/_duckdb.abi3.so\n\n"
        "build _duckdb.abi3.so: phony duckdb-python/_duckdb.abi3.so\n"
    )


def test_a_permissive_file_passes(tmp_path):
    """Every compiled path in a row, every licence allowed: no problem."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["engine/src/core/a.cpp", "third_party/fmt/format.cc"],
        includes=["third_party/fmt/include"],
    )
    assert _licences.problems(repo, "MIT") == []


def test_a_gpl_row_fails(tmp_path):
    """A row under the GPL is named, with ADR 0066."""
    repo = scratch(
        tmp_path,
        [row("readline", "GPL-3.0-only", ["third_party/readline"])],
        ["third_party/readline/a.c"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "readline" in found[0]
    assert "GPL-3.0-only" in found[0]
    assert "ADR 0066" in found[0]


def test_a_choice_takes_the_permissive_licence(tmp_path):
    """An OR with one allowed licence passes; an AND with a copyleft one fails."""
    repo = scratch(
        tmp_path,
        [
            row("mbedtls", "Apache-2.0 OR GPL-2.0-or-later", ["third_party/mbedtls"]),
            row("mixed", "(MIT AND LGPL-2.1-only)", ["third_party/mixed"]),
        ],
        ["third_party/mbedtls/a.c", "third_party/mixed/b.c"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "mixed" in found[0]


def test_a_missing_library_fails(tmp_path):
    """A compiled file or include directory in no row is named, with its fix."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["third_party/fmt/format.cc", "third_party/zlib/inflate.c"],
        includes=["third_party/snappy"],
    )
    found = _licences.problems(repo, "MIT")
    assert any("third_party/zlib/inflate.c" in p for p in found)
    assert any("third_party/snappy" in p for p in found)
    assert all("Fix:" in p for p in found)


def test_a_path_outside_the_repository_matches_a_pattern(tmp_path):
    """The build environment's headers, gone after the build, still count."""
    repo = scratch(
        tmp_path,
        [row("nanobind", "BSD-3-Clause", ["*/site-packages/nanobind"])],
        ["engine/src/a.cpp"],
    )
    db = repo / BUILD / "compile_commands.json"
    entries = json.loads(db.read_text())
    gone = "/gone/lib/python3.12/site-packages"
    entries[0]["command"] += f" -isystem {gone}/nanobind/include -I{gone}/other"
    db.write_text(json.dumps(entries))
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert f"{gone}/other" in found[0]


def test_a_stale_include_inside_the_repository_is_ignored(tmp_path):
    """An include directory of the repository that does not exist holds
    nothing the build could read."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    db = repo / BUILD / "compile_commands.json"
    entries = json.loads(db.read_text())
    entries[0]["command"] += f" -I{repo / 'third_party/none/include'}"
    db.write_text(json.dumps(entries))
    assert _licences.problems(repo, "MIT") == []


def test_a_licence_file_that_is_not_there_fails(tmp_path):
    """A row's licence text must exist when it is a path of the repository."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"], text="third_party/fmt/LICENSE")],
        ["third_party/fmt/format.cc"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "third_party/fmt/LICENSE" in found[0]


def test_a_licence_text_changed_since_its_row_fails(tmp_path):
    """A licence file whose SHA-256 is not the row's digest is named, with both
    digests and the fix: a human reads the new text before the row passes."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["third_party/fmt/format.cc"],
    )
    (repo / "LICENSE").write_text("GNU General Public License\n")
    now = hashlib.sha256(b"GNU General Public License\n").hexdigest()
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "fmt" in found[0]
    assert "LICENSE" in found[0]
    assert PINNED in found[0]
    assert now in found[0]
    assert "Fix:" in found[0]


def test_a_licence_file_without_a_digest_fails(tmp_path):
    """A row whose licence text is a file needs its digest."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"], digest="")],
        ["third_party/fmt/format.cc"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "no digest" in found[0]
    assert PINNED in found[0]


def test_a_licence_link_needs_no_digest(tmp_path):
    """A row whose licence text is a web page has none to pin: a dash."""
    repo = scratch(
        tmp_path,
        [
            row(
                "cldr",
                "Unicode-3.0",
                ["third_party/cldr"],
                text="https://x/l",
                digest="—",
            )
        ],
        ["third_party/cldr/a.c"],
    )
    assert _licences.problems(repo, "MIT") == []


def test_notice_names_every_library(tmp_path):
    """NOTICE without a library's section fails."""
    repo = scratch(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["third_party/fmt/format.cc"],
        notice="## other\n",
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "NOTICE" in found[0]


def test_numpys_licence_must_be_allowed(tmp_path):
    """numpy's License-Expression is checked as a row's is."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    assert _licences.problems(repo, "BSD-3-Clause AND MIT") == []
    found = _licences.problems(repo, "BSD-3-Clause AND GPL-2.0-only")
    assert len(found) == 1
    assert "numpy" in found[0]


def test_no_build_names_the_fix(tmp_path):
    """Without the wheel's build there is nothing to check against."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "THIRD_PARTY.md").write_text(HEADER)
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "Fix: uv sync --locked" in found[0]


def test_a_foreign_archive_linked_into_duckdb_fails(tmp_path, monkeypatch):
    """A link input not built in the build directory is named; the system's
    libraries and frameworks pass. The link line is macOS's, so the check
    reads it as macOS's wherever the test runs."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    build = repo / BUILD
    write_link(
        build,
        [
            "duckdb-python/libduckdb_static.a",
            "/opt/homebrew/lib/libfoo.a",
            "-Wl,-force_load,/elsewhere/libbar.a",
            "-L/opt/homebrew/lib",
            "-lbaz",
            "/usr/lib/libz.dylib",
            "-framework",
            "Accelerate",
            "-ldl",
        ],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 4
    assert any("-lbaz" in p for p in found)
    assert any("/opt/homebrew/lib/libfoo.a" in p for p in found)
    assert any("/elsewhere/libbar.a" in p for p in found)
    assert any("-L/opt/homebrew/lib" in p for p in found)
    assert all("Fix:" in p for p in found)


def test_only_the_systems_libraries_are_linked_by_name(tmp_path):
    """-l names pass only for the system's own libraries."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    names = ["dl", "m", "pthread", "c", "c++", "System", "rt", "stdc++", "gcc_s"]
    write_link(repo / BUILD, [f"-l{n}" for n in names] + ["-lssl"])
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "-lssl" in found[0]


def test_an_xcode_like_folder_is_not_the_sdk(monkeypatch):
    """Of /Applications, an Xcode's `.app` alone is the system's on macOS."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    assert not _licences._system_link("/Applications/XcodeEvil/x.h")
    assert _licences._system_link("/Applications/Xcode_27.2.app/Contents/x.h")


def test_a_name_or_directory_in_the_next_token_is_checked_alike(tmp_path):
    """``-l ssl`` and ``-L /opt/homebrew/lib``, the name or directory as the
    next token, are checked as ``-lssl`` and ``-L/opt/homebrew/lib`` are;
    ``-l dl`` passes."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    write_link(
        repo / BUILD,
        ["-l", "ssl", "-l", "dl", "-L", "/opt/homebrew/lib"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 2
    assert any("-lssl" in p for p in found)
    assert any("-L/opt/homebrew/lib" in p for p in found)


def test_on_linux_only_libc_and_the_compiler_runtime_pass(tmp_path, monkeypatch):
    """Outside macOS, /usr/lib/ is not exempt as a whole: libc's and the
    compiler runtime's files are, another library there is not."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    write_link(
        repo / BUILD,
        [
            "/usr/lib/x86_64-linux-gnu/libc.so.6",
            "/lib/x86_64-linux-gnu/libm.so.6",
            "/usr/lib/gcc/x86_64-linux-gnu/14/libgcc.a",
            "/usr/lib/x86_64-linux-gnu/libssl.so.3",
        ],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "libssl" in found[0]


def facts(tmp_path, rows, compiled, link):
    """A scratch repository whose one build is Bazel's facts folder,
    ``build/bazel``: `compiled` its compiled.txt, `link` its link.txt."""
    repo = tmp_path / "repo"
    build = repo / "build" / "bazel"
    build.mkdir(parents=True)
    (repo / "LICENSE").write_text(LICENCE)
    (repo / "THIRD_PARTY.md").write_text(HEADER + "".join(rows))
    names = [r.split("|")[1].strip() for r in rows]
    (repo / "NOTICE").write_text("".join(f"## {n}\n\ntext\n\n" for n in names))
    (build / "compiled.txt").write_text("".join(f"{p}\n" for p in compiled))
    (build / "link.txt").write_text("".join(f"{i}\n" for i in link))
    return repo


def test_a_facts_folder_is_read_as_a_build(tmp_path, monkeypatch):
    """Bazel's facts, a source of a row and one archive inside the build,
    pass as CMake's compile database and link do."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    repo = facts(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["engine/src/core/a.cpp", "third_party/fmt/format.cc"],
        ["engine/bazel/duckdb/lib/libduckdb_static.a", "-framework Accelerate"],
    )
    assert _licences.problems(repo, "MIT") == []


def test_a_place_of_the_facts_in_no_row_fails(tmp_path, monkeypatch):
    """A place of compiled.txt that no row holds is named, with its fix."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    repo = facts(
        tmp_path,
        [row("fmt", "MIT", ["third_party/fmt"])],
        ["third_party/fmt/format.cc", "third_party/zlib/inflate.c"],
        ["engine/bazel/duckdb/lib/libduckdb_static.a"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "third_party/zlib/inflate.c" in found[0]
    assert "Fix:" in found[0]


def test_only_the_build_identity_is_ours_of_what_bazel_generates(tmp_path, monkeypatch):
    """Bazel's build identity header is sqlearn's own; another file Bazel
    generates under engine/src is not, and needs its row."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    identity = "<build>/engine/src/core/build_identity_header/build_identity.hpp"
    other = "<build>/engine/src/core/generated_elsewhere.c"
    repo = facts(tmp_path, [], [identity, other], [])
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert other in found[0]


def test_a_foreign_archive_in_the_facts_link_fails(tmp_path, monkeypatch):
    """An archive from outside the build in link.txt fails as build.ninja's
    does."""
    monkeypatch.setattr(_licences.sys, "platform", "darwin")
    repo = facts(
        tmp_path,
        [],
        ["engine/src/core/a.cpp"],
        ["engine/bazel/duckdb/lib/libduckdb_static.a", "/opt/homebrew/lib/libz.a"],
    )
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "/opt/homebrew/lib/libz.a is linked into _duckdb (bazel)" in found[0]
    assert "Fix:" in found[0]


def test_a_build_without_the_link_statement_fails(tmp_path):
    """No _duckdb link in build.ninja is a problem, not a pass."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    (repo / BUILD / "build.ninja").write_text("rule x\n  command = x\n")
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "_duckdb" in found[0]


def test_a_term_allowed_for_one_row_passes_only_for_it(tmp_path):
    """ADR 0066's amendment allows Unicode-DFS-2015 for utf8proc alone, and
    0BSD and CC0-1.0 for numpy alone; anywhere else they fail."""
    repo = scratch(
        tmp_path,
        [
            row("utf8proc", "MIT AND Unicode-DFS-2015", ["third_party/utf8proc"]),
            row("fmt", "MIT AND 0BSD", ["third_party/fmt"]),
        ],
        ["third_party/utf8proc/a.c", "third_party/fmt/b.cc"],
    )
    found = _licences.problems(repo, "BSD-3-Clause AND 0BSD AND CC0-1.0")
    assert len(found) == 1
    assert "fmt" in found[0]
    assert "0BSD" in found[0]
    found = _licences.problems(repo, "MIT AND Unicode-DFS-2015")
    assert any("numpy" in p and "Unicode-DFS-2015" in p for p in found)


def test_the_terms_allowed_for_one_row_are_printed_with_it(
    tmp_path, monkeypatch, capsys
):
    """Each run prints, for each term allowed for its row alone, the row using
    it and the ADR that allows it."""
    repo = scratch(
        tmp_path,
        [row("utf8proc", "MIT AND Unicode-DFS-2015", ["third_party/utf8proc"])],
        ["third_party/utf8proc/a.c"],
    )
    monkeypatch.chdir(repo)
    monkeypatch.setattr(_licences, "_numpy_expression", lambda: "BSD-3-Clause AND 0BSD")
    assert _licences.cli([]) == 0
    out = capsys.readouterr().out
    assert "Unicode-DFS-2015 passes for utf8proc, by ADR 0066" in out
    assert "0BSD passes for numpy, by ADR 0066" in out
    assert "awaiting" not in out
    assert "CC0-1.0" not in out


def test_numpy_without_a_license_expression_names_the_fix(tmp_path):
    """numpy's metadata with no License-Expression is a problem with a fix."""
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    found = _licences.problems(repo, None)
    assert len(found) == 1
    assert "numpy" in found[0]
    assert "Fix:" in found[0]


def test_the_spdx_expressions_evaluate():
    """AND needs every term, OR one, WITH an exception is refused."""
    allowed = _licences.allowed_expression
    assert allowed("MIT")
    assert allowed("(BSD-2-Clause OR BSL-1.0) AND Zlib")
    assert allowed("BSD-3-Clause OR GPL-2.0-only")
    assert not allowed("MIT AND GPL-2.0-only")
    assert not allowed("Apache-2.0 WITH LLVM-exception")
    assert not allowed("CC-BY-SA-4.0")
    with pytest.raises(ValueError, match="SPDX"):
        allowed("MIT AND")


def test_the_real_file_passes_against_the_wheels_build():
    """THIRD_PARTY.md, NOTICE and numpy, against the last build of the wheel
    (``uv sync`` makes it)."""
    expression = metadata.metadata("numpy")["License-Expression"]
    found = _licences.problems(REPO, expression)
    # In full: pytest's own words stop at the first few letters.
    assert found == [], "\n".join(found)


RUNTIME = "GPL-3.0-or-later WITH GCC-exception-3.1"
"""libstdc++'s and libgcc's licence, ADR 0066's amendment of 2026-12-01."""

TOOLSET = "/opt/rh/gcc-toolset-14/root/usr/lib/gcc/x86_64-redhat-linux/14"
"""Where manylinux's GCC keeps its runtime."""


def write_map(repo, *inputs):
    """Write GNU ld's map of _duckdb, with a member of each archive and each
    object of `inputs`, after one of the build's own."""
    lines = ["Archive member included to satisfy reference by file (symbol)", ""]
    for path in ("duckdb-python/libduckdb_static.a", *inputs):
        shown = f"{path}(member.o)" if path.endswith(".a") else path
        lines += [shown, "    duckdb-python/x.cpp.o (symbol)"]
    (repo / BUILD / "_duckdb.map").write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize("name", ["libstdc++", "libgcc"])
def test_the_runtime_exception_passes_for_the_compilers_runtime(tmp_path, name):
    """ADR 0066's amendment allows the GPL with GCC's runtime exception for
    libstdc++ and libgcc."""
    repo = scratch(tmp_path, [row(name, RUNTIME, ["*/lib.a"])], ["engine/src/a.cpp"])
    assert _licences.problems(repo, "MIT") == []


@pytest.mark.parametrize(
    ("name", "spdx"),
    [
        ("readline", RUNTIME),
        ("libstdc++", "GPL-3.0-or-later"),
        ("libstdc++", "GPL-3.0-or-later WITH Classpath-exception-2.0"),
        ("libstdc++", "GPL-2.0-or-later WITH GCC-exception-3.1"),
        ("libstdc++", "MIT AND GPL-3.0-or-later"),
        ("libgomp", RUNTIME),
    ],
)
def test_the_gpl_passes_for_nothing_else(tmp_path, name, spdx):
    """The amendment is for two libraries and one licence with one exception:
    another library, or the GPL without it, fails as before."""
    repo = scratch(tmp_path, [row(name, spdx, ["*/lib.a"])], ["engine/src/a.cpp"])
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert name in found[0]
    assert "ADR 0066" in found[0]


def test_the_runtime_exception_is_printed_with_its_rows(tmp_path):
    """Each run says which rows the amendment lets pass, and its date."""
    table = _licences.rows(HEADER + row("libgcc", RUNTIME, ["*/libgcc.a"]))
    lines = _licences.allowed_for_uses(table, "MIT")
    assert len(lines) == 1
    assert "libgcc" in lines[0]
    assert RUNTIME in lines[0]
    assert "amended 2026-12-01" in lines[0]


@pytest.mark.parametrize(
    "path",
    [
        f"{TOOLSET}/libstdc++_nonshared.a",
        f"{TOOLSET}/libgcc.a",
        f"{TOOLSET}/crtbeginS.o",
        "/usr/lib/gcc/x86_64-linux-gnu/14/libstdc++.a",
        "/usr/lib/x86_64-linux-gnu/libssl.a",
    ],
)
def test_a_static_library_the_linker_took_by_itself_needs_a_row(
    tmp_path, monkeypatch, path
):
    """The compiler adds its runtime to the link without build.ninja naming it:
    the linker's map does, and what it holds is listed or fails."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    write_map(repo, path)
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert path in found[0]
    assert "Fix:" in found[0]


def test_a_static_library_in_a_row_passes(tmp_path, monkeypatch):
    """Both runtimes listed, what the linker took of them passes."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(
        tmp_path,
        [
            row("libstdc++", RUNTIME, ["*/libstdc++.a", "*/libstdc++_nonshared.a"]),
            row("libgcc", RUNTIME, ["*/libgcc.a", "*/crtbeginS.o"]),
        ],
        ["engine/src/a.cpp"],
    )
    write_map(
        repo,
        f"{TOOLSET}/libstdc++_nonshared.a",
        f"{TOOLSET}/libgcc.a",
        f"{TOOLSET}/crtbeginS.o",
    )
    assert _licences.problems(repo, "MIT") == []


START = "LGPL-2.1-or-later WITH AdditionRef-glibc-start-files"
"""glibc's start files' licence, ADR 0066's amendment of 2026-12-01."""

GLIBC = "glibc's start files"
"""Their row's name."""


@pytest.mark.parametrize(
    "path",
    [
        "/lib/../lib64/crti.o",
        "/lib/../lib64/crtn.o",
        "/usr/lib64/libc_nonshared.a",
        "/usr/lib64/libmvec_nonshared.a",
        "/usr/lib64/libc.a",
    ],
)
def test_what_is_taken_of_glibc_needs_a_row(tmp_path, monkeypatch, path):
    """glibc's pieces are listed as any other's, or fail."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    write_map(repo, path)
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert path in found[0]


def test_glibcs_start_files_pass_by_their_row(tmp_path, monkeypatch):
    """ADR 0066's amendment allows them, under the LGPL with their exception."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    start = row(GLIBC, START, ["*/crti.o", "*/crtn.o", "*/libc_nonshared.a"])
    repo = scratch(tmp_path, [start], ["engine/src/a.cpp"])
    write_map(
        repo,
        "/lib/../lib64/crti.o",
        "/lib/../lib64/crtn.o",
        "/usr/lib64/libc_nonshared.a",
    )
    assert _licences.problems(repo, "MIT") == []


@pytest.mark.parametrize(
    ("name", "spdx"),
    [
        (GLIBC, "LGPL-2.1-or-later"),
        ("libmvec", START),
        ("libstdc++", START),
        (GLIBC, RUNTIME),
    ],
)
def test_the_lgpl_passes_for_nothing_else(tmp_path, name, spdx):
    """The exception is the start files' alone, and the LGPL without it fails."""
    repo = scratch(tmp_path, [row(name, spdx, ["*/x.o"])], ["engine/src/a.cpp"])
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert name in found[0]


def test_an_archive_opened_and_not_used_is_not_in_the_wheel(tmp_path, monkeypatch):
    """The map's LOAD line says the linker opened an archive; what it took is
    named with its member."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    with (repo / BUILD / "_duckdb.map").open("a") as out:
        out.write("LOAD /usr/lib64/libmvec_nonshared.a\n")
    assert _licences.problems(repo, "MIT") == []


@pytest.mark.parametrize("path", ["libc.a", "libmvec_nonshared.a"])
def test_the_real_rows_hold_none_of_the_rest_of_glibc(path):
    """Only the files read and found to carry the exception are in the row."""
    table = _licences.rows((REPO / "THIRD_PARTY.md").read_text(encoding="utf-8"))
    assert _licences.owner(f"/usr/lib64/{path}", table) is None


def test_the_real_files_list_glibcs_start_files():
    """THIRD_PARTY.md and NOTICE name them, with the permission's own words."""
    table = _licences.rows((REPO / "THIRD_PARTY.md").read_text(encoding="utf-8"))
    assert [r.spdx for r in table if r.name == GLIBC] == [START]
    for path in ("crti.o", "crtn.o", "libc_nonshared.a"):
        found = _licences.owner(f"/usr/lib64/{path}", table)
        assert found is not None
        assert found.name == GLIBC
    notice = (REPO / "NOTICE").read_text(encoding="utf-8")
    section = notice.partition(f"\n## {GLIBC}\n")[2].partition("\n## ")[0]
    assert "unlimited\npermission to link the compiled version" in section


def test_on_linux_a_build_without_its_map_fails(tmp_path, monkeypatch):
    """No map is a problem, not a pass: what the linker took is not known."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    (repo / BUILD / "_duckdb.map").unlink()
    found = _licences.problems(repo, "MIT")
    assert len(found) == 1
    assert "_duckdb.map" in found[0]
    assert "Fix:" in found[0]


@pytest.mark.parametrize("name", ["libstdc++", "libgcc"])
def test_the_real_files_list_the_compilers_runtime(name):
    """THIRD_PARTY.md and NOTICE name both, as ADR 0066 allows them."""
    table = _licences.rows((REPO / "THIRD_PARTY.md").read_text(encoding="utf-8"))
    assert [r.spdx for r in table if r.name == name] == [RUNTIME]
    notice = (REPO / "NOTICE").read_text(encoding="utf-8")
    section = notice.partition(f"\n## {name}\n")[2].partition("\n## ")[0]
    assert "GCC RUNTIME LIBRARY EXCEPTION" in section


def test_what_the_build_made_needs_no_row_by_its_full_path(tmp_path, monkeypatch):
    """An archive of the build itself, named in the map by its whole path, is
    not from outside."""
    monkeypatch.setattr(_licences.sys, "platform", "linux")
    repo = scratch(tmp_path, [], ["engine/src/a.cpp"])
    write_map(repo, (repo / BUILD / "libours.a").resolve().as_posix())
    assert _licences.problems(repo, "MIT") == []


LOCKED = "/r/tools/.pixi/envs/default"
"""Where the locked Clang finds its library and glibc's files."""


@pytest.mark.parametrize("triple", ["x86_64", "aarch64"])
@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("lib/gcc/{}-conda-linux-gnu/16.2.0/libstdc++.a", "libstdc++"),
        ("lib/gcc/{}-conda-linux-gnu/16.2.0/libgcc.a", "libgcc"),
        ("lib/gcc/{}-conda-linux-gnu/16.2.0/libgcc_eh.a", "libgcc"),
        ("lib/gcc/{}-conda-linux-gnu/16.2.0/crtbeginS.o", "libgcc"),
        ("lib/gcc/{}-conda-linux-gnu/16.2.0/crtendS.o", "libgcc"),
        ("{}-conda-linux-gnu/sysroot/usr/lib64/crti.o", GLIBC),
        ("{}-conda-linux-gnu/sysroot/usr/lib64/crtn.o", GLIBC),
        ("{}-conda-linux-gnu/sysroot/usr/lib64/libc_nonshared.a", GLIBC),
        ("{}-conda-linux-gnu/sysroot/usr/lib64/libmvec_nonshared.a", None),
        ("lib/libz.a", None),
    ],
)
def test_the_locked_toolchains_runtime_is_in_a_row(triple, path, name):
    """What Clang adds to the link by itself, and nothing else of the lock's."""
    table = _licences.rows((REPO / "THIRD_PARTY.md").read_text(encoding="utf-8"))
    found = _licences.owner(f"{LOCKED}/{path.format(triple)}", table)
    assert (found and found.name) == name


@pytest.mark.parametrize(
    ("name", "version"),
    [("libstdc++", "16.2.0"), ("libgcc", "16.2.0"), (GLIBC, "2.28")],
)
def test_a_row_is_of_the_locked_toolchain(name, version):
    """The one that links what ships (ADR 0085): GCC's of the container is gone."""
    text = (REPO / "THIRD_PARTY.md").read_text(encoding="utf-8")
    (line,) = [x for x in text.splitlines() if x.startswith(f"| {name} |")]
    assert f"| {version} (conda-forge's" in line
    assert "manylinux" not in line
    lock = (REPO / "tools" / "pixi.lock").read_text(encoding="utf-8")
    for place in ("linux-64", "linux-aarch64"):
        packages = {
            "libstdc++": f"libstdcxx-devel_{place}-{version}-",
            "libgcc": f"libgcc-devel_{place}-{version}-",
            GLIBC: f"sysroot_{place}-{version}-",
        }
        assert packages[name] in lock


@pytest.mark.parametrize(
    "words",
    [
        "Copyright 2018 Ulf Adams",
        "Boost Software License, Version 1.0",
        "Copyright (c) 1994 Hewlett-Packard Company",
        "Copyright (c) 1996 Silicon Graphics Computer Systems, Inc.",
    ],
)
def test_the_notice_names_what_libstdcxx_holds_of_others(words):
    """The wheel holds all it uses of libstdc++, and that holds Ryu and the first
    STL's code, with terms of their own."""
    notice = (REPO / "NOTICE").read_text(encoding="utf-8")
    section = notice.partition("\n## libstdc++\n")[2].partition("\n## ")[0]
    assert words in " ".join(section.split())
