"""The layering check: each group's ``deps`` against what it includes.

On a scratch tree of ``engine/src/<group>/`` and ``engine/tests/<group>/``
files, with the groups written by hand, as the manifest would hold them.
"""

import json
import re
import subprocess

import pytest

from validation import _layering

SHARED = ("engine/src/bindings", "engine/extension")
"""The manifest's shared directories."""


def _group(name, depends=()):
    """Return a group of `name` built on `depends`, claiming nothing."""
    return _layering.Group(name=name, dir=f"engine/src/{name}", depends=tuple(depends))


def _write(root, files):
    """Write each of `files`, a path relative to `root` and its text."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_an_include_of_a_group_not_depended_on_is_refused(tmp_path):
    """``raw`` reaching ``crash``'s header without naming it is one problem."""
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/crash/h.hpp": "#pragma once\n",
            "engine/src/raw/a.cpp": '#include "core/x.hpp"\n#include "crash/h.hpp"\n',
        },
    )
    groups = {
        "core": _group("core"),
        "raw": _group("raw", ["core"]),
        "crash": _group("crash"),
    }
    found = _layering.problems(tmp_path, groups, shared=SHARED)
    assert len(found) == 1
    assert "raw" in found[0]
    assert "crash" in found[0]
    assert 'engine/src/raw/a.cpp:2: #include "crash/h.hpp"' in found[0]
    assert "Fix: add crash to deps" in found[0]


def test_an_include_of_a_group_not_depended_on_in_its_tests_is_refused(tmp_path):
    """A group's tests include only what the group may."""
    _write(
        tmp_path,
        {
            "engine/src/raw/a.cpp": "int a() { return 1; }\n",
            "engine/tests/raw/test_a.cpp": '#include "crash/h.hpp"\n',
        },
    )
    groups = {"raw": _group("raw"), "crash": _group("crash")}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "engine/tests/raw/test_a.cpp:1" in found
    assert "Fix: add crash to deps" in found


def test_an_angle_include_counts(tmp_path):
    """``<core/x.hpp>`` names ``core`` as ``"core/x.hpp"`` does."""
    path = tmp_path / "a.cpp"
    path.write_text("#include <core/x.hpp>\n#include <vector>\n", encoding="utf-8")
    assert _layering.included(path, ["core", "raw"]) == {"core"}


def test_an_include_in_a_comment_counts(tmp_path):
    """A commented-out include still names its group: it fails safe."""
    path = tmp_path / "a.cpp"
    path.write_text('// #include "core/x.hpp"\n', encoding="utf-8")
    assert _layering.included(path, ["core"]) == {"core"}


def test_an_include_naming_no_group_is_ignored(tmp_path):
    """The standard library's, third parties' and generated headers name none."""
    path = tmp_path / "a.cpp"
    path.write_text(
        "#include <catch2/catch_test_macros.hpp>\n"
        "#include <cpptrace/basic.hpp>\n"
        '#include "build_identity.hpp"\n'
        "#  include <string>\n",
        encoding="utf-8",
    )
    assert _layering.included(path, ["core", "raw"]) == set()


def test_a_dependency_of_a_dependency_must_be_named(tmp_path):
    """``crash`` on ``raw`` on ``core`` names ``core`` too."""
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/raw/r.hpp": '#include "core/x.hpp"\n',
            "engine/src/crash/c.cpp": '#include "raw/r.hpp"\n',
        },
    )
    groups = {
        "core": _group("core"),
        "raw": _group("raw", ["core"]),
        "crash": _group("crash", ["raw"]),
    }
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "Fix: add core to deps of crash" in found


def test_a_dependency_nothing_includes_is_stale(tmp_path):
    """``raw`` naming ``core`` while including nothing of it is stale."""
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/raw/a.cpp": '#include "raw/a.hpp"\n',
            "engine/src/raw/a.hpp": "#pragma once\n",
        },
    )
    groups = {"core": _group("core"), "raw": _group("raw", ["core"])}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "stale" in found
    assert "Fix:" in found


def test_a_dependency_only_the_tests_include_is_stale(tmp_path):
    """A group's ``deps`` are for its own code: its tests do not count."""
    _write(
        tmp_path,
        {
            "engine/src/raw/a.cpp": "int a() { return 1; }\n",
            "engine/tests/raw/test_a.cpp": '#include "core/x.hpp"\n',
        },
    )
    groups = {"core": _group("core"), "raw": _group("raw", ["core"])}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "stale" in found


def test_a_cycle_is_refused(tmp_path):
    """``a`` on ``b`` on ``a`` is one problem naming both."""
    _write(
        tmp_path,
        {
            "engine/src/a/a.cpp": '#include "b/b.hpp"\n',
            "engine/src/b/b.hpp": '#include "a/a.hpp"\n',
            "engine/src/a/a.hpp": "#pragma once\n",
        },
    )
    groups = {"a": _group("a", ["b"]), "b": _group("b", ["a"])}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "groups a, b depend on one another in a cycle" in found
    assert "Fix:" in found


def test_a_group_including_the_bindings_is_refused(tmp_path):
    """A group never reaches into a shared directory."""
    _write(
        tmp_path,
        {
            "engine/src/bindings/guard.hpp": "#pragma once\n",
            "engine/src/core/x.cpp": '#include "bindings/guard.hpp"\n',
        },
    )
    groups = {"core": _group("core")}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "engine/src/core/x.cpp:1" in found
    assert "engine/src/bindings" in found
    assert "Fix:" in found


def test_the_bindings_may_include_any_group(tmp_path):
    """The shared directories are no group's files: nothing checks them."""
    _write(
        tmp_path,
        {
            "engine/src/bindings/module.cpp": '#include "core/x.hpp"\n',
            "engine/src/core/x.hpp": "#pragma once\n",
        },
    )
    groups = {"core": _group("core")}
    assert _layering.problems(tmp_path, groups, shared=SHARED) == []


def test_the_command_reports_each_problem_and_fails(tmp_path, capsys):
    """``python -m validation._layering`` prints the problems, exit 1."""
    manifest = _bazel_manifest(tmp_path / "groups.json", {"core": (), "raw": ()})
    _write(tmp_path, {"engine/src/raw/a.cpp": '#include "core/x.hpp"\n'})
    argv = ["--root", str(tmp_path), "--manifest", str(manifest)]
    assert _layering.cli(argv) == 1
    assert "Fix: add core to deps" in capsys.readouterr().out
    _write(tmp_path, {"engine/src/raw/a.cpp": "int a() { return 1; }\n"})
    assert _layering.cli(argv) == 0


def test_the_command_needs_a_manifest(tmp_path):
    """There is no default build to read the groups from: Bazel's manifest
    is named, or the command refuses to run."""
    with pytest.raises(SystemExit):
        _layering.cli(["--root", str(tmp_path)])


def test_a_file_git_ignores_is_not_checked(tmp_path):
    """In a repository, a git-ignored file is skipped; an untracked one is not."""
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    _write(
        tmp_path,
        {
            ".gitignore": "engine/src/raw/ignored.cpp\n",
            "engine/src/raw/ignored.cpp": '#include "crash/h.hpp"\n',
            "engine/src/raw/new.cpp": '#include "core/x.hpp"\n',
        },
    )
    groups = {"raw": _group("raw"), "core": _group("core"), "crash": _group("crash")}
    (found,) = _layering.problems(tmp_path, groups, shared=SHARED)
    assert "engine/src/raw/new.cpp:1" in found


def test_an_include_climbing_out_with_dots_is_refused(tmp_path):
    """``"../core/x.hpp"`` in a group or its tests is refused, with its fix."""
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/raw/a.cpp": '#include "../core/x.hpp"\n',
            "engine/tests/raw/test_a.cpp": '#include "../../src/raw/a.hpp"\n',
        },
    )
    groups = {"core": _group("core"), "raw": _group("raw")}
    found = _layering.problems(tmp_path, groups, shared=SHARED)
    assert len(found) == 2
    assert 'engine/src/raw/a.cpp:1: #include "../core/x.hpp"' in found[0]
    assert "engine/tests/raw/test_a.cpp:1" in found[1]
    assert all("Fix: include by the group's path from engine/src" in f for f in found)


def _bazel_manifest(path, groups, shared=SHARED):
    """Write a manifest of Bazel's groups (//engine:groups): each group's
    name, folder and group dependencies, and the shared directories."""
    manifest = {
        "groups": [
            {"name": n, "dir": f"engine/src/{n}", "depends": list(d)}
            for n, d in groups.items()
        ],
        "shared": list(shared),
    }
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_a_stale_dependency_from_a_bazel_manifest_is_refused(tmp_path, capsys):
    """``--manifest`` reads Bazel's groups; a stale ``deps`` entry fails,
    its fix naming the group's ``sq_group`` in its BUILD.bazel."""
    manifest = _bazel_manifest(tmp_path / "groups.json", {"core": (), "raw": ("core",)})
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/raw/a.cpp": "int a() { return 1; }\n",
        },
    )
    argv = ["--root", str(tmp_path), "--manifest", str(manifest)]
    assert _layering.cli(argv) == 1
    out = capsys.readouterr().out
    assert "group raw's deps names core" in out and "stale" in out
    assert "Fix: remove core from deps of raw in its sq_group" in out
    assert "engine/src/raw/BUILD.bazel" in out
    _write(tmp_path, {"engine/src/raw/a.cpp": '#include "core/x.hpp"\n'})
    assert _layering.cli(argv) == 0


def test_a_group_folder_no_manifest_names_is_refused(tmp_path, capsys):
    """A folder under engine/src that is neither a group of the manifest
    nor a shared directory fails, named; given by ``--folder`` too."""
    manifest = _bazel_manifest(tmp_path / "groups.json", {"core": ()})
    _write(
        tmp_path,
        {
            "engine/src/core/x.hpp": "#pragma once\n",
            "engine/src/bindings/b.cpp": '#include "core/x.hpp"\n',
            "engine/src/extra/y.cpp": "int y() { return 1; }\n",
        },
    )
    argv = ["--root", str(tmp_path), "--manifest", str(manifest)]
    assert _layering.cli(argv) == 1
    out = capsys.readouterr().out
    assert "engine/src/extra" in out and "Fix:" in out
    assert "engine/src/bindings" not in out
    (tmp_path / "engine/src/extra/y.cpp").unlink()
    assert _layering.cli(argv) == 0
    capsys.readouterr()
    assert _layering.cli([*argv, "--folder", "core", "--folder", "other"]) == 1
    assert "engine/src/other" in capsys.readouterr().out


def test_the_manifest_reads_as_groups(tmp_path):
    """``read`` gives each group with its folder and dependencies, and the
    shared directories."""
    manifest = _bazel_manifest(tmp_path / "groups.json", {"a": (), "b": ("a",)})
    groups, shared = _layering.read(manifest)
    assert groups["b"] == _layering.Group(name="b", dir="engine/src/b", depends=("a",))
    assert shared == SHARED


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (None, "could not be read"),
        ('{"groups": [', "could not be read"),
        ('{"shared": []}', "holds no list of groups"),
        ('{"groups": [{"dir": "engine/src/a"}], "shared": []}', "a group with no name"),
        (
            '{"groups": [{"name": "a", "depends": []}], "shared": []}',
            "has no directory",
        ),
        (
            '{"groups": [{"name": "a", "dir": "d", "depends": ["z"]}], "shared": []}',
            "depends on unknown z",
        ),
        (
            '{"groups": [{"name": "a", "dir": "d", "depends": "b"}], "shared": []}',
            "not a list",
        ),
    ],
)
def test_a_manifest_that_cannot_be_read_says_why(tmp_path, capsys, text, said):
    """A missing, broken or malformed manifest is ``Unreadable``, and the
    command fails naming why, with its fix."""
    manifest = tmp_path / "groups.json"
    if text is not None:
        manifest.write_text(text, encoding="utf-8")
    with pytest.raises(_layering.Unreadable, match=re.escape(said)):
        _layering.read(manifest)
    argv = ["--root", str(tmp_path), "--manifest", str(manifest)]
    assert _layering.cli(argv) == 1
    out = capsys.readouterr().out
    assert said in out
    assert "Fix: build //engine:groups" in out


def test_closure_follows_depends():
    """The groups named and every group they are built on, transitively."""
    groups = {
        "core": _group("core"),
        "raw": _group("raw", ["core"]),
        "crash": _group("crash", ["raw"]),
        "other": _group("other"),
    }
    assert _layering.closure(groups, ["crash"]) == {"crash", "raw", "core"}
    assert _layering.closure(groups, []) == set()
    with pytest.raises(_layering.Unreadable, match="nowhere"):
        _layering.closure(groups, ["nowhere"])
