"""The module's fingerprints, per C++ group, and the shared part.

On a scratch repository of two groups, ``a`` and ``b`` built on it, with a
hand-written manifest and ``compile_commands.json`` naming real files, the
real compiler and the real clang. ``ninja`` is a script printing the build's
``link.txt``, the module's link command.
"""

import json
import re
import subprocess

import pytest

from validation import _ctest, _groups


def _changed(before, after):
    """Return the parts that differ: ``shared`` and the groups' names."""
    names = {n for n in before.groups if before.groups[n] != after.groups[n]}
    return names | ({"shared"} if before.shared != after.shared else set())


def test_a_comment_edited_within_its_line_keeps_every_fingerprint(scratch):
    """``// x`` becoming ``// y`` moves no line: nothing reruns."""
    before = scratch.prints()
    scratch.write("a/one.cpp", '#include "a/one.hpp"\n// y\nint one() { return 1; }\n')
    assert scratch.prints() == before


def test_a_comment_inside_a_string_is_code(scratch):
    """What looks like a comment in a literal, raw or not, is the literal's."""
    scratch.write("a/one.cpp", 'const char *s = "// x";\nauto r = R"(/* x */)";\n')
    before = scratch.prints()
    scratch.write("a/one.cpp", 'const char *s = "// y";\nauto r = R"(/* x */)";\n')
    middle = scratch.prints()
    scratch.write("a/one.cpp", 'const char *s = "// y";\nauto r = R"(/* y */)";\n')
    assert _changed(before, middle) == {"a", "b"}
    assert _changed(middle, scratch.prints()) == {"a", "b"}


def test_a_comment_line_added_changes_its_group_and_those_built_on_it(scratch):
    """A line moved reaches users through a ``PreconditionError``'s line."""
    before = scratch.prints()
    scratch.write(
        "a/one.cpp", '#include "a/one.hpp"\n// x\n// more\nint one() { return 1; }\n'
    )
    assert _changed(before, scratch.prints()) == {"a", "b"}


def test_a_code_change_in_b_leaves_a_alone(scratch):
    """Only the group whose code changed, and none it is built on."""
    before = scratch.prints()
    scratch.write("b/two.cpp", '#include "a/one.hpp"\nint two() { return 2; }\n')
    assert _changed(before, scratch.prints()) == {"b"}


def test_a_header_of_a_read_by_b_changes_both_once(scratch, monkeypatch):
    """The header counts for ``a`` alone, and reaches ``b`` through ``a``."""
    before = scratch.prints()
    scratch.write("a/one.hpp", "#pragma once\nint one();\nint other();\n")
    real = _groups.stripped
    seen = []

    def counted(path):
        seen.append(path.name)
        return real(path)

    monkeypatch.setattr(_groups, "stripped", counted)
    after = scratch.prints()
    assert _changed(before, after) == {"a", "b"}
    assert seen.count("one.hpp") == 1


def test_a_header_of_a_group_not_depended_on_still_reaches_its_reader(scratch):
    """Fail safe: a header read across groups adds the group it belongs to."""
    manifest = scratch.build / "sq_groups.json"
    data = json.loads(manifest.read_text())
    data["groups"][1]["depends"] = []
    manifest.write_text(json.dumps(data))
    before = scratch.prints()
    scratch.write("a/one.hpp", "#pragma once\nint one();\nint other();\n")
    assert _changed(before, scratch.prints()) == {"a", "b"}


def test_a_header_in_no_group_counts_for_each_group_reading_it(scratch):
    """Fail safe: a header under ``engine/src`` that no group holds."""
    scratch.write("loose.hpp", "int loose();\n")
    scratch.write("b/two.cpp", '#include "loose.hpp"\nint two() { return 2; }\n')
    before = scratch.prints()
    scratch.write("loose.hpp", "int loose();\nint more();\n")
    assert _changed(before, scratch.prints()) == {"b"}


def test_a_header_outside_engine_src_counts_for_its_reader(scratch):
    """A header the compiler reads anywhere in the tree, outside a submodule."""
    include = scratch.root / "engine" / "include" / "sq"
    include.mkdir(parents=True)
    (include / "x.hpp").write_text("int x();\n")
    scratch.write("b/two.cpp", '#include "sq/x.hpp"\nint two() { return 2; }\n')
    before = scratch.prints()
    (include / "x.hpp").write_text("int x();\nint y();\n")
    assert _changed(before, scratch.prints()) == {"b"}


def test_a_header_in_a_submodule_is_left_to_its_pin(scratch, tmp_path):
    """A submodule's files change with its pin, which the shared part holds."""
    include = _submodule(scratch, tmp_path, "engine/include")
    (include / "dep.hpp").write_text("int dep();\n")
    scratch.write("b/two.cpp", '#include "dep.hpp"\nint two() { return 2; }\n')
    before = scratch.prints()
    (include / "dep.hpp").write_text("int dep();\nint other();\n")
    assert scratch.prints() == before


def test_a_file_of_any_suffix_another_group_holds_counts_for_its_reader(scratch):
    """``b`` reads ``a/table.def``, which none of ``a``'s sources read."""
    scratch.write("a/table.def", "X(1)\n")
    scratch.write(
        "b/two.cpp",
        '#define X(n) int f##n();\n#include "a/table.def"\nint two() { return 2; }\n',
    )
    before = scratch.prints()
    scratch.write("a/table.def", "X(1)\nX(2)\n")
    assert "b" in _changed(before, scratch.prints())


def test_a_file_of_any_suffix_a_shared_entry_reads_changes_the_shared_part(scratch):
    """A shared directory's file counts when the compiler reads it."""
    scratch.write("bindings/table.def", "X(1)\n")
    scratch.write(
        "bindings/module.cpp",
        '#define X(n) int f##n();\n#include "bindings/table.def"\n',
    )
    before = scratch.prints()
    scratch.write("bindings/table.def", "X(1)\nX(2)\n")
    assert _changed(before, scratch.prints()) == {"shared"}


def test_a_flag_of_an_entry_in_no_group_changes_the_shared_part(scratch):
    """Spec 5.1: every compile flag that is not a group's is shared."""
    before = scratch.prints()
    scratch.flags["bindings/module.cpp"] = ["-DSQ_EXTRA=1"]
    scratch.entries()
    assert _changed(before, scratch.prints()) == {"shared"}


def test_a_response_files_contents_change_its_entry(scratch):
    """``@file`` in a compile entry or the link line: its bytes are read."""
    response = scratch.root / "flags.rsp"
    response.write_text("-DSQ_A=1\n")
    scratch.flags["b/two.cpp"] = [f"@{response}"]
    scratch.entries()
    before = scratch.prints()
    response.write_text("-DSQ_A=2\n")
    assert _changed(before, scratch.prints()) == {"b"}
    link = scratch.build / "link.rsp"
    link.write_text("-Wl,-dead_strip\n")
    scratch.link(f"{scratch.compiler} -bundle -o _duckdb.abi3.so @link.rsp")
    first = scratch.prints()
    link.write_text("-Wl,-x\n")
    assert _changed(first, scratch.prints()) == {"shared"}


def test_a_generated_source_or_its_flags_change_the_shared_part(scratch):
    """A source the build writes (a unity file, say), outside every group."""
    unity = scratch.build / "unity" / "unity.cpp"
    unity.parent.mkdir()
    unity.write_text("int unity() { return 0; }\n")
    scratch.flags[str(unity)] = []
    scratch.entries()
    first = scratch.prints()
    unity.write_text("int unity() { return 1; }\n")
    second = scratch.prints()
    assert _changed(first, second) == {"shared"}
    scratch.flags[str(unity)] = ["-O3"]
    scratch.entries()
    assert _changed(second, scratch.prints()) == {"shared"}


def test_a_header_of_a_vanished_build_environment_is_left_to_the_pins(scratch):
    """uv deletes its build environment (nanobind's headers) after a build.

    ``-M`` then fails, so what Ninja recorded at the build is read instead;
    without a record, the entry is unreadable.
    """
    gone = scratch.root.parent / "builds-v0" / ".tmpGone" / "include"
    scratch.flags["bindings/module.cpp"] = ["-isystem", str(gone)]
    module = scratch.src / "bindings" / "module.cpp"
    helper = scratch.root / "engine" / "include" / "helper.hpp"
    helper.parent.mkdir()
    helper.write_text("int helper();\n")
    module.write_text('#include <nanobind/nanobind.h>\n#include "helper.hpp"\n')
    scratch.entries()
    with pytest.raises(_groups.Unreadable, match=re.escape("module.cpp")):
        scratch.prints()
    (scratch.build / "deps.txt").write_text(
        "CMakeFiles/sq.dir/module.cpp.o: #deps 3, deps mtime 1 (VALID)\n"
        f"    {module}\n    {gone}/nanobind/nanobind.h\n    {helper}\n\n"
    )
    before = scratch.prints()
    module.write_text(module.read_text() + "int m();\n")
    second = scratch.prints()
    assert _changed(before, second) == {"shared"}
    helper.write_text("int helper();\nint more();\n")
    assert _changed(second, scratch.prints()) == {"shared"}


def test_a_group_a_shared_entry_reads_is_part_of_the_shared_part(scratch):
    """The bindings read ``a``'s header: any change in ``a`` reruns everything.

    Spec 5.2: what the module runs at start-up is shared.
    """
    scratch.write("bindings/module.cpp", '#include "a/one.hpp"\nint m();\n')
    before = scratch.prints()
    scratch.write("a/one.cpp", '#include "a/one.hpp"\n// x\nint one() { return 7; }\n')
    assert _changed(before, scratch.prints()) == {"a", "b", "shared"}


def test_the_shared_groups_are_the_closure_of_those_shared_entries_read(scratch):
    """The bindings read ``b``'s header: ``b`` and ``a`` under it are shared;
    with no such read, no group is."""
    assert scratch.prints().shared_groups == frozenset()
    scratch.write("b/two.hpp", "#pragma once\nint two();\n")
    scratch.write("bindings/module.cpp", '#include "b/two.hpp"\nint m();\n')
    assert scratch.prints().shared_groups == {"a", "b"}


IDENTITY = """#pragma once

#define SQ_SQLEARN_VERSION "{version}"
#define SQ_DUCKDB_VERSION "2.0.1"
#define SQ_COMPILER "AppleClang 21.0.0.21000401"
"""


@pytest.fixture
def own(monkeypatch):
    """Set sqlearn's installed version: ``own("0.1.dev5+g1234567")``."""

    def set_version(version):
        monkeypatch.setattr(_groups, "_own_version", lambda: version)

    return set_version


def test_a_new_commit_alone_changes_no_fingerprint(scratch, own):
    """``build_identity.hpp``'s version counts by its release part alone.

    Its dev, local and date parts change with each commit, as
    ``validation._cases.environment`` says of sqlearn's version.
    """
    identity = scratch.build / "generated" / "build_identity.hpp"
    identity.parent.mkdir()
    scratch.flags["a/one.cpp"] = [f"-I{identity.parent}"]
    scratch.write(
        "a/one.cpp", '#include "build_identity.hpp"\nint one() { return 1; }\n'
    )
    scratch.entries()

    def built(version, text=IDENTITY):
        own(version)
        identity.write_text(text.format(version=version))
        return scratch.prints()

    before = built("0.1.dev719+ge19d484f4.d20261127")
    assert built("0.1.dev720+gabcdef012") == before
    assert built("0.1") == before
    assert _changed(before, built("0.2.dev1+g1234567")) == {"a", "b", "shared"}
    other = IDENTITY.replace("2.0.1", "2.0.2")
    assert _changed(before, built("0.1", other)) == {"a", "b", "shared"}


@pytest.mark.parametrize("dated", ["installed", "built"])
def test_an_uncommitted_file_alone_changes_no_fingerprint(scratch, own, dated):
    """The date is added when one is, as the checks' own outputs are: the package
    has it and the installed module not, or the other way round."""
    clean, dirty = "0.1.dev5+g1234567", "0.1.dev5+g1234567.d20261201"
    own(dirty if dated == "installed" else clean)

    def flagged(version):
        flag = f'-DEXT_VERSION_SQLEARN="{version}"'
        scratch.flags["bindings/module.cpp"] = [flag]
        scratch.entries()
        return scratch.prints()

    before = flagged(clean)
    assert flagged(dirty) == before
    assert flagged("0.1.dev5+g1234567.d20261202") == before
    for another in ("0.1.dev5+g1234567.d2026", "0.1.dev5+g1234567.1"):
        assert _changed(before, flagged(another)) == {"shared"}


def test_another_packages_dev_version_is_kept(scratch, own):
    """Only sqlearn's own version is cut: another package's changes the part."""
    own("0.1.dev5+g1234567")
    scratch.flags["bindings/module.cpp"] = ["-DDEP_VERSION=3.2.dev7+gabcdef012"]
    scratch.entries()
    before = scratch.prints()
    scratch.flags["bindings/module.cpp"] = ["-DDEP_VERSION=3.2.dev8+gabcdef012"]
    scratch.entries()
    assert _changed(before, scratch.prints()) == {"shared"}


def test_a_version_that_cannot_be_read_cuts_nothing(scratch, own):
    """Without sqlearn's version, a new commit reruns: over-run, never hidden."""
    own(None)
    scratch.flags["bindings/module.cpp"] = ["-DEXT_VERSION_SQLEARN=0.1.dev5+g1234567"]
    scratch.entries()
    before = scratch.prints()
    scratch.flags["bindings/module.cpp"] = ["-DEXT_VERSION_SQLEARN=0.1.dev6+g7654321"]
    scratch.entries()
    assert _changed(before, scratch.prints()) == {"shared"}


def test_a_new_commit_alone_changes_no_shared_part(scratch, own):
    """sqlearn's version in the extension's flags and a generated source.

    ``-DEXT_VERSION_SQLEARN`` and DuckDB's generated ``sqlearn_describe.c``
    carry it; only its release part counts.
    """
    extension = scratch.root / "engine" / "extension" / "src" / "ext.cpp"
    extension.parent.mkdir()
    extension.write_text("const char *v = EXT_VERSION_SQLEARN;\n")
    describe = scratch.build / "codegen" / "sqlearn_describe.c"
    describe.parent.mkdir()
    scratch.flags[str(describe)] = []

    def built(version):
        own(version)
        scratch.flags[str(extension)] = [f'-DEXT_VERSION_SQLEARN="{version}"']
        scratch.entries()
        describe.write_text(f'const char *extension_version = "{version}";\n')
        return scratch.prints()

    before = built("0.1.dev719+ge19d484f4.d20261127")
    assert built("0.1.dev720+gabcdef012") == before
    assert built("0.1") == before
    assert _changed(before, built("0.2.dev1+g1234567")) == {"shared"}


def test_a_compile_flag_changes_the_group(scratch):
    """A flag of ``b``'s compile entry reruns ``b``, not ``a`` nor everything."""
    before = scratch.prints()
    scratch.flags["b/two.cpp"] = ["-DSQ_EXTRA=1"]
    scratch.entries()
    assert _changed(before, scratch.prints()) == {"b"}


def test_the_link_command_changes_the_shared_part(scratch):
    """The module's link command, not a group's, carries flags of no source."""
    before = scratch.prints()
    scratch.link(f"{scratch.compiler} -bundle -Wl,-dead_strip -o _duckdb.abi3.so")
    assert _changed(before, scratch.prints()) == {"shared"}


def _git(root, *args):
    """Run git in `root`, as a committer, letting a local path be a submodule."""
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "-c",
            "protocol.file.allow=always",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _submodule(scratch, tmp_path, path="engine/duckdb"):
    """Add a submodule of two commits at `path`, checked out at the second."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q")
    for number in (1, 2):
        (origin / "f.txt").write_text(f"{number}\n")
        _git(origin, "add", ".")
        _git(origin, "commit", "-qm", str(number))
    _git(scratch.root, "submodule", "add", "-q", str(origin), path)
    return scratch.root / path


def test_a_pin_build_table_or_compiler_changes_the_shared_part(
    scratch, tmp_path, monkeypatch
):
    """A submodule's checked-out commit, ``[tool.scikit-build]`` and the
    compiler: shared."""
    sub = _submodule(scratch, tmp_path)
    first = scratch.prints()
    _git(sub, "checkout", "-q", "HEAD~1")
    second = scratch.prints()
    assert _changed(first, second) == {"shared"}
    pyproject = scratch.root / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + 'build-dir = "build/{cache_tag}"\n')
    third = scratch.prints()
    assert _changed(second, third) == {"shared"}
    real = _ctest.compiler
    monkeypatch.setattr(_ctest, "compiler", lambda build: real(build) + " (another)")
    assert _changed(third, scratch.prints()) == {"shared"}


def test_a_submodule_checked_out_elsewhere_changes_the_shared_part(scratch, tmp_path):
    """The index still pins the old commit, yet what is built is the new one."""
    sub = _submodule(scratch, tmp_path)
    _git(scratch.root, "add", "engine/duckdb")
    pinned = scratch.prints()
    _git(sub, "checkout", "-q", "HEAD~1")
    assert _changed(pinned, scratch.prints()) == {"shared"}


def test_a_nested_submodule_checked_out_elsewhere_changes_the_shared_part(
    scratch, tmp_path
):
    """The submodules inside a submodule (DuckDB under duckdb-python) count."""
    inner = tmp_path / "inner"
    inner.mkdir()
    _git(inner, "init", "-q")
    for number in (1, 2):
        (inner / "g.txt").write_text(f"{number}\n")
        _git(inner, "add", ".")
        _git(inner, "commit", "-qm", str(number))
    sub = _submodule(scratch, tmp_path)
    _git(sub, "submodule", "add", "-q", str(inner), "external")
    _git(sub, "commit", "-qm", "nest")
    before = scratch.prints()
    _git(sub / "external", "checkout", "-q", "HEAD~1")
    assert _changed(before, scratch.prints()) == {"shared"}


def test_a_project_table_left_out_keeps_the_shared_part(scratch):
    """Only the build tables of ``pyproject.toml`` count, not its others."""
    before = scratch.prints()
    pyproject = scratch.root / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text().replace('name = "scratch"', 'name = "other"')
    )
    assert scratch.prints() == before


def test_the_coverage_wheels_override_keeps_the_shared_part(scratch):
    """The audit's override, taken only under ``AUDIT_ENV``, is no setting of
    the normal wheel; an override taken otherwise is."""
    before = scratch.prints()
    pyproject = scratch.root / "pyproject.toml"
    plain = pyproject.read_text()
    pyproject.write_text(
        plain + "\n[[tool.scikit-build.overrides]]\n"
        f"if.env.{_groups.AUDIT_ENV} = true\n"
        'build-dir = "build/coverage-{cache_tag}"\n'
        'cmake.define.SQ_FLAVOR = "coverage"\n'
    )
    assert scratch.prints() == before
    pyproject.write_text(
        plain + "\n[[tool.scikit-build.overrides]]\n"
        'if.platform-system = "^darwin$"\n'
        'cmake.define.SQ_FLAVOR = "coverage"\n'
    )
    assert scratch.prints().shared != before.shared


def test_a_source_no_compile_entry_lists_is_unreadable(scratch):
    """A source the build does not compile cannot be fingerprinted: refused."""
    scratch.write("a/three.cpp", "int three() { return 3; }\n")
    with pytest.raises(_groups.Unreadable, match=re.escape("a/three.cpp")):
        scratch.prints()


def test_a_windows_source_is_read_as_its_text_on_another_platform(scratch):
    """A source only Windows' build compiles (named ``*_windows.cpp``, or
    under ``engine/tests/msvc/``) has no compile entry on the Mac or Linux:
    it is not refused there, and its text is still in its group's
    fingerprint, so an edit of it reruns the group."""
    scratch.write("a/three_windows.cpp", "int three() { return 3; }\n")
    before = scratch.prints()
    scratch.write("a/three_windows.cpp", "int three() { return 4; }\n")
    after = scratch.prints()
    assert before.groups["a"] != after.groups["a"]


@pytest.mark.parametrize(
    ("platform", "other"), [("darwin", False), ("linux", False), ("win32", True)]
)
def test_blas_and_the_gram_group_are_another_platforms_on_windows(
    monkeypatch, platform, other
):
    """BLAS is Accelerate on macOS and OpenBLAS on Linux; Windows builds none
    until its port resumes (#89): ``raw/blas.cpp``, the gram group, their
    tests and the extension's ``sqlearn_gram`` are compiled on the Mac and
    Linux, so on Windows no compile entry builds them and they are another
    platform's. Every other source of raw, and the rest of the extension,
    stays this platform's."""
    monkeypatch.setattr(_groups.sys, "platform", platform)
    for name in (
        "engine/src/raw/blas.cpp",
        "engine/src/gram/moments.cpp",
        "engine/tests/raw/test_blas.cpp",
        "engine/tests/gram/test_moments.cpp",
        "/checkout/engine/src/gram/moments.cpp",
        "engine/extension/src/gram_function.cpp",
        "engine/fuzz/fuzz_moments.cpp",
        "engine/fuzz/replay_moments.cpp",
        "engine/fuzz/moments_property.hpp",
    ):
        assert _groups.other_platform(name) is other, name
    assert not _groups.other_platform("engine/src/raw/buffer.cpp")
    assert not _groups.other_platform("engine/src/raw/blas.hpp")
    assert not _groups.other_platform("engine/src/raw/borrowed.hpp")
    assert not _groups.other_platform("engine/extension/src/gram_function.hpp")
    assert not _groups.other_platform("engine/extension/src/sqlearn_extension.cpp")


@pytest.mark.parametrize(
    ("platform", "other"), [("darwin", False), ("linux", False), ("win32", True)]
)
def test_lapack_and_the_linalg_group_are_another_platforms_on_windows(
    monkeypatch, platform, other
):
    """LAPACK is Accelerate's on macOS and OpenBLAS's on Linux; Windows
    builds none until its port resumes (#89): ``raw/lapack.cpp``, the linalg
    group and their tests are compiled on the Mac and Linux, so on Windows no
    compile entry builds them and they are another platform's. raw's header
    stays this platform's everywhere."""
    monkeypatch.setattr(_groups.sys, "platform", platform)
    for name in (
        "engine/src/raw/lapack.cpp",
        "engine/tests/raw/test_lapack.cpp",
        "engine/src/linalg/eigh.cpp",
        "engine/src/linalg/matrix.hpp",
        "engine/tests/linalg/test_eigh.cpp",
        "/checkout/engine/src/linalg/eigh.cpp",
        "engine/src/linalg/",
        "engine/extension/src/linalg_functions.cpp",
        "engine/fuzz/fuzz_linalg.cpp",
        "engine/fuzz/replay_linalg.cpp",
        "engine/fuzz/linalg_property.hpp",
    ):
        assert _groups.other_platform(name) is other, name
    assert not _groups.other_platform("engine/src/raw/lapack.hpp")
    assert not _groups.other_platform("engine/extension/src/linalg_functions.hpp")
    assert _groups.other_platform("engine/src/raw/blas.cpp") is (platform == "win32")


def test_a_missing_manifest_or_compile_database_is_unreadable(scratch):
    """Without what it reads, the fingerprint says what is missing."""
    (scratch.build / "compile_commands.json").unlink()
    with pytest.raises(_groups.Unreadable, match=re.escape("compile_commands.json")):
        scratch.prints()
    (scratch.build / "sq_groups.json").write_text('{"groups": [')
    with pytest.raises(_groups.Unreadable, match=re.escape("sq_groups.json")):
        _groups.load(scratch.build)
    (scratch.build / "sq_groups.json").unlink()
    with pytest.raises(_groups.Unreadable, match=re.escape("sq_groups.json")):
        _groups.load(scratch.build)


def test_the_manifest_loads_as_groups(scratch):
    """``load`` gives each group with its claims, and the shared directories."""
    groups, shared = _groups.load(scratch.build)
    assert groups["b"] == _groups.Group(
        name="b",
        dir="engine/src/b",
        depends=("a",),
        python_tests=("tests/test_b.py",),
        validation=(),
        bench=(),
    )
    assert shared == ("engine/src/bindings", "engine/extension")


def _group(name, depends=()):
    """Return a group of `name` built on `depends`, claiming nothing."""
    return _groups.Group(
        name=name,
        dir=f"engine/src/{name}",
        depends=tuple(depends),
        python_tests=(),
        validation=(),
        bench=(),
    )


def test_closure_follows_depends():
    """The groups named and every group they are built on, transitively."""
    groups = {
        "core": _group("core"),
        "raw": _group("raw", ["core"]),
        "crash": _group("crash", ["raw"]),
        "other": _group("other"),
    }
    assert _groups.closure(groups, ["crash"]) == {"crash", "raw", "core"}
    assert _groups.closure(groups, []) == set()
    with pytest.raises(_groups.Unreadable, match="nowhere"):
        _groups.closure(groups, ["nowhere"])


def test_identity_of_no_uses_covers_every_group():
    """``None`` uses every group; a use covers its closure only."""
    groups = {"a": _group("a"), "b": _group("b", ["a"]), "c": _group("c")}
    prints = _groups.Fingerprints(
        shared="s", groups={"a": "1", "b": "2", "c": "3"}, manifest={}
    )
    every = _groups.identity(prints, groups, None)
    assert every == _groups.identity(prints, groups, ["a", "b", "c"])
    assert every != _groups.identity(prints, groups, ["b"])
    c_changed = _groups.Fingerprints(
        shared="s", groups={"a": "1", "b": "2", "c": "4"}, manifest={}
    )
    assert _groups.identity(prints, groups, ["b"]) == _groups.identity(
        c_changed, groups, ["b"]
    )
    assert _groups.identity(c_changed, groups, None) != every
    shared_changed = _groups.Fingerprints(shared="t", groups=prints.groups, manifest={})
    assert _groups.identity(shared_changed, groups, ["b"]) != _groups.identity(
        prints, groups, ["b"]
    )


def test_the_build_directories_follow_the_pythons_cache_tag(tmp_path):
    """scikit-build-core builds in ``build/{cache_tag}`` (pyproject's
    ``build-dir``): another Python's fingerprints, and the audit's, read its
    own build, never 3.12's."""
    import sys
    from pathlib import Path

    script = (
        "import sys\n"
        "sys.implementation.cache_tag = 'cpython-399'\n"
        "from validation import _audit, _groups\n"
        "print(_groups.WHEEL_BUILD, _audit.COVERAGE_BUILD)\n"
    )
    repo = Path(__file__).resolve().parents[2]
    out = subprocess.run(
        [sys.executable, "-c", script],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert out == ["build/cpython-399", "build/coverage-cpython-399"]


def test_a_new_object_of_a_group_leaves_the_shared_part(scratch):
    """A group's own objects in the link line change nothing shared."""
    link = f"{scratch.compiler} -bundle -o _duckdb.abi3.so"
    scratch.link(link)
    before = scratch.prints()
    scratch.link(f"{link} engine/CMakeFiles/sq_b.dir/b/three.cpp.o")
    assert _changed(before, scratch.prints()) == set()


def test_the_fingerprints_carry_the_manifest_they_read(scratch):
    """The callers read the manifest from the fingerprints, not a second load."""
    build = scratch.build
    assert scratch.prints().manifest == _groups.load(build)[0]


class ScikitBuildRedirectingFinder:
    """A stand-in for scikit-build-core's editable hook, by its class name:
    the two things of it ``installed_build`` reads."""

    def __init__(self, path, packages=("sqlearn",)):
        self.path = str(path)
        self.known_source_files = {name: f"/src/{name}" for name in packages}


def test_the_installed_build_is_the_one_the_editable_hook_names(tmp_path, monkeypatch):
    """One stable-ABI wheel serves every Python, so the environment of
    another Python can hold a wheel built under the floor: the hook
    installed with it names the directory that built it, whatever this
    Python's own tag is."""
    import sys

    built = tmp_path / "build" / "cpython-399"
    monkeypatch.setattr(sys, "meta_path", [ScikitBuildRedirectingFinder(built)])
    assert _groups.installed_build(tmp_path) == built


def test_without_a_hook_the_installed_build_follows_this_pythons_tag(
    tmp_path, monkeypatch
):
    """No editable sqlearn here: the build is where this Python would make it."""
    import sys

    monkeypatch.setattr(sys, "meta_path", [])
    assert _groups.installed_build(tmp_path) == tmp_path / _groups.WHEEL_BUILD


def test_a_hook_of_another_checkout_is_not_this_ones_build(tmp_path, monkeypatch):
    """The sqlearn installed here was built in another working tree: this
    tree's build is still its own."""
    import sys

    other = tmp_path / "elsewhere" / "build" / "cpython-399"
    repo = tmp_path / "repo"
    monkeypatch.setattr(sys, "meta_path", [ScikitBuildRedirectingFinder(other)])
    assert _groups.installed_build(repo) == repo / _groups.WHEEL_BUILD


def test_another_packages_hook_is_not_sqlearns_build(tmp_path, monkeypatch):
    """Another package installed editable by scikit-build-core has a hook
    too: only the one that holds sqlearn names sqlearn's build."""
    import sys

    theirs = ScikitBuildRedirectingFinder(tmp_path / "build" / "theirs", ("other",))
    monkeypatch.setattr(sys, "meta_path", [theirs])
    assert _groups.installed_build(tmp_path) == tmp_path / _groups.WHEEL_BUILD


def test_the_build_environments_place_is_no_part_of_a_fingerprint(tmp_path):
    """A wheel is built in uv's own environment and an editable install in the
    project's, into one build folder: what each holds is pinned, and its place
    must not make every test look changed."""
    own = f"-I{tmp_path}/.venv/lib/python3.12/site-packages/nanobind/include"
    uvs = "-I/home/u/.cache/uv/builds-v0/.tmpAbC/lib/python3.12/site-packages/"
    uvs += "nanobind/include"
    assert _groups._normal(own, tmp_path) == _groups._normal(uvs, tmp_path)
    source = f"{tmp_path}/.venvs/x/a.cpp"
    assert _groups._normal(source, tmp_path) == "<root>/.venvs/x/a.cpp"
