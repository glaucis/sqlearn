"""Tests of the day-to-day loop's stages on the Mac (``validation._loop``).

A scratch repository's justfile has every recipe a stage runs, each a
stand-in that logs its run, and a stand-in Bazel (``SQ_BAZEL``) logs each
command into the same log, so a test reads the order the stages ran in.
Nothing real is built or run, but the one test that reads the real
justfile's types.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from validation import _command, _linux_vm, _loop, _passes, _windows_vm

HOME = Path(__file__).resolve().parents[2]

TESTS = {
    "//engine/src/core:core_test": [],
    "//engine/src/core:tidy": ["check", "check_analysis"],
    "//engine/src/core:iwyu": ["check", "check_includes"],
    "//engine/src/core:headers": ["check", "check_headers"],
    "//engine/extension:sql_test": [],
    "//validation:validate_gram_test": [],
    "//validation:validate_linalg_test": [],
    "//validation:validate_dist_test": [],
    "//validation:validate_agg_test": [],
    "//validation:validate_preprocessing_test": [],
    "//tests/a:test_a": [],
    "//tests/a:test_a_py313": ["full"],
    "//tests/a:pins_test": ["push"],
    "//:docs_test": ["check_docs"],
    "//engine/module:module_test": [],
    **{
        f"//a:{kind}": ["check", f"check_{kind}"]
        for kind in (
            *("format", "lint", "spelling", "typing", "docstrings", "links"),
            *("libraries", "devdata", "stubs", "workflows"),
        )
    },
}
"""The stand-in's tests and their tags: one or more a type, a twin of the
full tier, a test of the push, and one of no type (``//engine/module``)."""

BAZEL = """#!{python}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
TESTS = {tests}
def lines(name):
    path = here / name
    return path.read_text().split() if path.exists() else []
if args[0] == "query":
    with open("calls.log", "a") as log:
        log.write("bazel query\\n")
    for label, tags in TESTS.items():
        attribute = [{{"name": "tags", "stringListValue": tags}}]
        rule = {{"name": label, "ruleClass": "py_test", "attribute": attribute}}
        print(json.dumps({{"type": "RULE", "rule": rule}}))
    sys.exit(0)
if args[0] not in ("test", "build"):
    sys.exit(0)
pattern = next(a for a in args if a.startswith("--target_pattern_file="))
labels = pathlib.Path(pattern.split("=", 1)[1]).read_text().split()
events = next(a for a in args if a.startswith("--build_event_json_file="))
with open("calls.log", "a") as log:
    log.write(f"bazel {{args[0]}} {{' '.join(labels)}}\\n")
line = {{"commandLineLabel": "canonical", "sections": []}}
found = [{{"id": {{"structuredCommandLine": {{}}}}, "structuredCommandLine": line}}]
failed = False
for label in labels:
    tags = TESTS[label]
    found.append({{
        "id": {{"targetConfigured": {{"label": label}}}},
        "configured": {{"targetKind": "py_test", "testSize": "SMALL", "tag": tags}},
    }})
    fails = label in lines(f"{{args[0]}}-fails")
    failed = failed or fails
    done = {{"targetCompleted": {{"label": label}}}}
    if label in lines("skipped"):
        found.append({{"id": done, "aborted": {{"reason": "SKIPPED"}}}})
        continue
    built = not (fails and args[0] == "build")
    found.append({{"id": done, "completed": {{"success": built}}}})
    if args[0] == "test":
        key = {{"testResult": {{"label": label}}}}
        status = "FAILED" if fails else "PASSED"
        found.append({{"id": key, "testResult": {{"status": status}}}})
text = "".join(json.dumps(e) + "\\n" for e in found)
pathlib.Path(events.split("=", 1)[1]).write_text(text)
sys.exit((3 if args[0] == "test" else 1) if failed else 0)
"""

RECIPES = {
    "fmt": {"python": "", "markdown": ""},
    "check": {
        **dict.fromkeys(
            (
                *("format", "lint", "spelling", "typing", "docstrings"),
                *("analysis", "headers", "links", "libraries", "devdata"),
                *("stubs", "workflows"),
            ),
            "bazel",
        ),
        "includes": "bazel', 'systems=macos",
        **dict.fromkeys(("lockfile", "secrets", "leftovers", "files"), ""),
        **dict.fromkeys(("commits", "attribution", "vulnerabilities"), ""),
    },
    "build": {"engine": "bazel", "module": "", "docs": "bazel"},
    "test": {"engine": "bazel", "sql": "bazel", "python": "bazel"},
    "validate": {
        "gram": "bazel",
        "linalg": "bazel",
        "dist": "bazel",
        "agg": "bazel",
        "preprocessing": "bazel",
    },
}
"""Each stand-in recipe ``_<task>-<type>``, by its ``[metadata]``."""


def justfile() -> str:
    """Return the scratch justfile: each recipe a stage runs logs its run;
    a recipe named in the file ``fails`` fails, one named in ``stops`` exits
    as a Ctrl-C does (130), and a line ``<recipe> <path>`` of the file
    ``edits`` makes that recipe append a line to the file at `path`."""
    text = ['set shell := ["bash", "-euo", "pipefail", "-c"]\n']
    for task, kinds in RECIPES.items():
        for kind, metadata in kinds.items():
            facts = f"[metadata('{metadata}')]\n" if metadata else ""
            text.append(
                f"# The stand-in {task} {kind}\n[private]\n{facts}"
                f"_{task}-{kind} depth:\n"
                f"    @echo {task}-{kind} >> calls.log\n"
                f"    @if grep -qx {task}-{kind} fails 2>/dev/null; then exit 4; fi\n"
                f"    @if grep -qx {task}-{kind} stops 2>/dev/null; then exit 130; fi\n"
                f"    @for f in $(sed -n 's/^{task}-{kind} //p' edits 2>/dev/null); "
                "do echo '# edited' >> \"$f\"; done\n"
            )
    text.append(
        "# The stand-in fast checks\n[private]\n[positional-arguments]\n"
        "_fast-checks *files:\n"
        '    @echo "fast-checks $*" >> calls.log\n'
    )
    return "\n".join(text)


def git(root, *args):
    """Run git in `root`, the environment's identity kept out."""
    who = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *who, *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture(autouse=True)
def no_cleans(monkeypatch):
    """The machines' daily cleans stand in, as ``test__command``'s do: the
    closing table's daily trim would otherwise run the real ones."""
    monkeypatch.setattr(_linux_vm, "clean", lambda **_: [])
    monkeypatch.setattr(_windows_vm, "compact", lambda *_, **__: [])


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A committed scratch repository on a Mac, with every stage's stand-in."""
    for name in [n for n in os.environ if n.startswith(("GIT_", "SQ_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("SQ_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(_command, "system", lambda: "macos")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "justfile").write_text(justfile())
    (root / ".gitignore").write_text("calls.log\nfails\nstops\nedits\n")
    (root / "kept.py").write_text("one = 1\n")
    (root / "notes.md").write_text("# Notes\n")
    git(root, "init", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    folder = tmp_path / "stand-in"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(BAZEL.format(python=sys.executable, tests=json.dumps(TESTS)))
    program.chmod(0o755)
    monkeypatch.setenv("SQ_BAZEL", str(program))
    return root


def calls(root):
    """Return what ran, in order: each recipe, each Bazel command."""
    log = root / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def row(text, name):
    """Return the closing table's row of the stage `name`."""
    found = [x for x in text.splitlines() if re.match(rf"\s*{re.escape(name)}\b", x)]
    assert found, text
    return found[-1]


def stage(name):
    """Return the Mac's stage called `name`."""
    return next(s for s in _loop.MAC_STAGES if s.name == name)


REST = " ".join(
    sorted(
        [
            *(f"//a:{k}" for k in ("format", "lint", "spelling", "typing")),
            *(f"//a:{k}" for k in ("docstrings", "links", "libraries", "devdata")),
            *(f"//a:{k}" for k in ("stubs", "workflows")),
            "//:docs_test",
            "//engine/module:module_test",
        ]
    )
)
"""The last stage's tests: the checks left, the docs' and the one of no type."""


def test_the_stages_run_in_diagram_16s_order(repo, capfd):
    """Format, the fast checks, compile, the C++ tests, the analysis, the
    module, SQL and validations, the Python tests, the rest of the tier:
    each Bazel stage one Bazel command, every stage passed in the table."""
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=False) == 0
    ran = [c for c in calls(repo) if c != "bazel query"]
    assert ran == [
        "fmt-python",
        "fmt-markdown",
        "fast-checks ",
        "bazel build //engine/src/core:core_test",
        "bazel test //engine/src/core:core_test",
        "bazel test //engine/src/core:headers //engine/src/core:iwyu "
        "//engine/src/core:tidy",
        "build-module",
        "bazel test //engine/extension:sql_test //validation:validate_agg_test "
        "//validation:validate_dist_test //validation:validate_gram_test "
        "//validation:validate_linalg_test //validation:validate_preprocessing_test",
        "bazel test //tests/a:test_a",
        "check-lockfile",
        "check-secrets",
        "check-leftovers",
        "check-files",
        f"bazel test {REST}",
    ]
    out = capfd.readouterr().out
    for each in _loop.MAC_STAGES:
        assert "passed" in row(out, each.name)


def test_a_failing_stage_stops_the_rest(repo, capfd):
    """The C++ tests fail: nothing after them runs, the table says which
    stage failed and that each later one was not run, and the code is the
    stage's."""
    (repo.parent / "stand-in" / "test-fails").write_text(
        "//engine/src/core:core_test\n"
    )
    code = _loop.run_stages(repo, _loop.MAC_STAGES, dry=False)
    assert code == 3
    ran = calls(repo)
    assert ran[-1] == "bazel test //engine/src/core:core_test"
    assert "build-module" not in ran
    out = capfd.readouterr().out
    assert "failed (exit 3)" in row(out, "C++ tests")
    names = [s.name for s in _loop.MAC_STAGES]
    for later in names[names.index("C++ tests") + 1 :]:
        assert "not run: C++ tests failed" in row(out, later)


def test_a_failing_plain_stage_stops_the_rest_too(repo, capfd):
    """A stage of recipes stops the loop as a Bazel stage does."""
    (repo / "fails").write_text("fmt-python\n")
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=False) == 4
    assert calls(repo) == ["fmt-python", "fmt-markdown"]
    assert "failed (exit 4)" in row(capfd.readouterr().out, "format")


def test_ctrl_c_in_a_recipe_stops_its_stage_and_the_loop(repo, capfd):
    """A Ctrl-C in the first formatter: no other recipe starts, the stage
    says stopped, and the loop's code is the shell's 130."""
    (repo / "stops").write_text("fmt-python\n")
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=False) == 130
    assert calls(repo) == ["fmt-python"]
    out = capfd.readouterr().out
    assert "stopped" in row(out, "format")
    assert "not run" in row(out, "fast checks")


def test_ctrl_c_in_a_recipe_starts_no_bazel_run_after_it(repo):
    """A Ctrl-C in the last stage's first check: its other checks and its
    Bazel run never start."""
    (repo / "stops").write_text("check-lockfile\n")
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=False) == 130
    ran = calls(repo)
    assert ran[-1] == "check-lockfile"
    assert ran.count("bazel query") == ran[: ran.index("check-lockfile")].count(
        "bazel query"
    )


def test_a_type_none_of_whose_tests_ran_here_fails_its_stage(repo, capfd):
    """Bazel passes, but every test of test sql was skipped as incompatible:
    nothing was proved, so the stage fails, as the type's row does in
    ``verify``, and the loop stops there."""
    (repo.parent / "stand-in" / "skipped").write_text("//engine/extension:sql_test\n")
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=False) == 1
    out = capfd.readouterr().out
    assert "test sql: failed: no test ran here" in out
    assert "failed (exit 1)" in row(out, "SQL and validations")
    assert "not run" in row(out, "Python tests")


def test_the_fast_checks_take_the_changed_files(repo):
    """Since the newest commit whose tree passed on macOS: the files edited
    and added, not those deleted, nor those unchanged."""
    _passes.record(repo, _passes.commit_tree(repo, "HEAD"), "macos")
    (repo / "kept.py").write_text("one = 2\n")
    (repo / "added.py").write_text("two = 2\n")
    (repo / "notes.md").unlink()
    assert stage("fast checks").run(repo) == 0
    assert calls(repo) == ["fast-checks added.py kept.py"]


def test_with_no_pass_the_fast_checks_take_every_file(repo):
    """No tree of HEAD's line passed: no file is named, so each tool reads
    the whole tree."""
    (repo / "kept.py").write_text("one = 2\n")
    assert stage("fast checks").run(repo) == 0
    assert calls(repo) == ["fast-checks "]


def test_with_nothing_changed_the_fast_checks_run_nothing(repo, capfd):
    """The working tree is the tree that passed: there is nothing to check."""
    _passes.record(repo, _passes.commit_tree(repo, "HEAD"), "macos")
    assert stage("fast checks").run(repo) == 0
    assert calls(repo) == []
    assert "no file changed" in capfd.readouterr().out


def test_a_dry_loop_runs_nothing_and_lists_the_stages(repo, capfd):
    """Each stage named with what it would run; no recipe, no Bazel."""
    assert _loop.run_stages(repo, _loop.MAC_STAGES, dry=True) == 0
    assert calls(repo) == []
    assert not _command.logs(repo).exists()
    out = capfd.readouterr().out
    for each in _loop.MAC_STAGES:
        assert "would run" in row(out, each.name)
    assert "check analysis includes headers" in row(out, "clang-tidy")


def test_the_cli_refuses_a_word(repo, capfd, monkeypatch):
    """``just loop`` is a plain command: no place, type or depth."""
    monkeypatch.chdir(repo)
    assert _loop.cli(["local"]) == _command.REFUSED
    assert calls(repo) == []
    assert "Fix: just loop" in capfd.readouterr().err


def test_the_stages_are_the_macs():
    """Every stage of the table runs on the Mac."""
    assert all("macos" in s.where for s in _loop.MAC_STAGES)


def test_the_rest_of_the_tier_covers_verify_locals_rows():
    """The stages together run every by-change row ``just verify local``
    runs on macOS, read from the real justfile as ``verify`` reads it, less
    those never recorded; and nothing else."""
    kinds = _command.verified(HOME, _command.VERIFIED)
    rows = {
        f"{k.task} {k.name}"
        for k in kinds
        if not (k.rows or k.full) and "macos" in k.systems
    }
    rows.add(_command.UNTYPED)
    covered = [name for s in _loop.MAC_STAGES for name in s.covers]
    assert len(covered) == len(set(covered)), covered
    never = {f"check {name}" for name in _loop.NEVER_RECORDED}
    assert set(covered) == rows - never


def test_a_passing_loop_records_macos(repo, capfd):
    """Every stage passed: the working tree's content is recorded as passed
    on macOS, an edit the formatters made included, and the loop says so."""
    (repo / "edits").write_text("fmt-python kept.py\n")
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 0
    tree = _passes.working_tree(repo)
    assert (repo / "kept.py").read_text().endswith("# edited\n")
    assert _passes.passed(repo, tree) == {"macos"}
    assert f"recorded: {tree} passed on macos" in capfd.readouterr().out


def test_a_pass_of_heads_content_says_head_can_be_pushed(repo, capfd):
    """Nothing uncommitted, nothing formatted: the content recorded is
    HEAD's, and the loop says so."""
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 0
    assert _passes.working_tree(repo) == _passes.commit_tree(repo, "HEAD")
    out = capfd.readouterr().out
    assert "is HEAD's content" in out
    assert "HEAD differs" not in out


def test_a_pass_of_uncommitted_content_says_to_commit_it(repo, capfd):
    """The formatters rewrote a committed file: the content recorded is not
    HEAD's, so a push of HEAD stays refused, and the loop says what to
    commit."""
    (repo / "edits").write_text("fmt-python kept.py\n")
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 0
    out = capfd.readouterr().out
    assert "HEAD differs" in out
    assert "git add -A" in out
    assert "is HEAD's content" not in out


def test_the_fast_checks_reuse_the_loops_key(repo, monkeypatch):
    """A passing loop takes the working tree's key twice, after the
    formatters and at the end: the fast checks are handed the first, never
    taking it again."""
    _passes.record(repo, _passes.commit_tree(repo, "HEAD"), "macos")
    (repo / "kept.py").write_text("one = 2\n")
    taken = []
    real = _passes.working_tree

    def counted(root):
        taken.append(root)
        return real(root)

    monkeypatch.setattr(_passes, "working_tree", counted)
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 0
    assert len(taken) == 2
    assert "fast-checks kept.py" in calls(repo)


def test_a_closed_pipe_ends_the_loop_quietly(repo, capfd, monkeypatch):
    """The reader went away (``just loop | head``): the loop ends with the
    shell's code for it, never a traceback."""
    monkeypatch.chdir(repo)
    monkeypatch.setattr(_command, "proved", lambda *_: True)

    def closed(root, *, dry):
        raise BrokenPipeError

    monkeypatch.setattr(_loop, "drive", closed)
    assert _loop.cli([]) == _command.CLOSED


def test_an_edit_during_the_run_records_nothing(repo, capfd):
    """A file changes after the formatters (an edit, the docs tagger): the
    content that passed is not the content as it stands, so nothing is
    recorded, and the loop fails, saying why, with a Fix: line."""
    before = _passes.working_tree(repo)
    (repo / "edits").write_text("check-files notes.md\n")
    code = _loop.loop(repo, _loop.MAC_STAGES, dry=False)
    assert code == 1
    after = _passes.working_tree(repo)
    assert after != before
    assert _passes.passed(repo, before) == frozenset()
    assert _passes.passed(repo, after) == frozenset()
    err = capfd.readouterr().err
    assert "changed during the loop" in err
    assert "Fix: just loop" in err


def with_submodule(root):
    """Add the submodule ``third_party/up`` to the scratch repository."""
    upstream = root.parent / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q", "-b", "main")
    (upstream / "a.txt").write_text("a\n")
    git(upstream, "add", "a.txt")
    git(upstream, "commit", "-qm", "first")
    git(
        root,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(upstream),
        "third_party/up",
    )
    git(root, "commit", "-qm", "the submodule")


def test_a_dirty_submodule_refuses_the_record(repo, capfd):
    """An edit inside a submodule: its tree records its HEAD alone, so a
    pass would name what was not tested. The loop refuses before any stage
    runs, naming the submodule in a Fix: line, and records nothing."""
    with_submodule(repo)
    (repo / "third_party" / "up" / "a.txt").write_text("b\n")
    code = _loop.loop(repo, _loop.MAC_STAGES, dry=False)
    assert code == _command.REFUSED
    assert calls(repo) == []
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()
    err = capfd.readouterr().err
    assert re.search(r"Fix: .*third_party/up", err), err


def test_a_submodule_made_dirty_during_the_run_records_nothing(repo, capfd):
    """A file appears inside a submodule while the stages run: the top
    tree is unchanged, but the end's check finds the submodule dirty."""
    with_submodule(repo)
    (repo / "edits").write_text("check-files third_party/up/new.txt\n")
    code = _loop.loop(repo, _loop.MAC_STAGES, dry=False)
    assert code == 1
    assert "check-files" in calls(repo)
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()
    err = capfd.readouterr().err
    assert re.search(r"Fix: .*third_party/up", err), err


def test_a_failing_loop_records_nothing(repo):
    """A stage fails: its code is the loop's, and nothing is recorded."""
    (repo.parent / "stand-in" / "test-fails").write_text("//tests/a:test_a\n")
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 3
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()


def test_a_dry_loop_records_nothing(repo):
    """A dry loop lists the stages, and records nothing."""
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=True) == 0
    assert calls(repo) == []
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()


def test_a_passing_loop_trims_the_record(repo, monkeypatch):
    """The loop trims the record after writing it."""
    trimmed = []
    monkeypatch.setattr(_passes, "trim", lambda root: trimmed.append(root) or [])
    assert _loop.loop(repo, _loop.MAC_STAGES, dry=False) == 0
    assert trimmed == [repo]


def names(stages):
    """Return the names of `stages`, in order."""
    return [s.name for s in stages]


def test_the_machines_stages_are_the_tables_where():
    """Each machine runs the Mac's stages that name its platform, in the same
    order: read from the table, never a list of its own; none writes."""
    for platform, stages in _loop.MACHINE_STAGES.items():
        assert stages == tuple(s for s in _loop.MAC_STAGES if platform in s.where)
        assert not any(s.writes for s in stages)
    assert set(_loop.MACHINE_STAGES) == {"linux-arm64", "windows-arm64"}


def test_the_linux_machine_runs_engine_the_analysis_module_sql_and_python():
    """Linux runs the compile, the C++ tests, the analysis and the headers,
    the module, the SQL tests and the validations, and the Python tests."""
    assert names(_loop.LINUX_STAGES) == [
        "compile",
        "C++ tests",
        "clang-tidy",
        "module",
        "SQL and validations",
        "Python tests",
    ]


def test_windows_runs_engine_and_python_alone():
    """Windows runs what GitHub's Windows runs: engine and python."""
    assert names(_loop.WINDOWS_STAGES) == ["compile", "C++ tests", "Python tests"]
    covered = [name for s in _loop.WINDOWS_STAGES for name in s.covers]
    assert covered == ["build engine", "test engine", "test python"]


def test_the_machine_words_are_the_loops_platform_entry():
    """The words a machine runs after ``just``: the loop with its platform."""
    assert _loop.machine_words("linux-arm64") == ["loop", "--platform", "linux-arm64"]


def test_the_linux_machine_runs_only_its_stages_and_records_nothing(
    repo, capfd, monkeypatch
):
    """``just loop --platform linux-arm64`` in the Linux machine runs its
    stages alone, no formatter and no fast check, and writes no record: the
    Mac writes every one (the machine shares its checkout)."""
    monkeypatch.setattr(_command, "system", lambda: "linux")
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.chdir(repo)
    assert _loop.cli(["--platform", "linux-arm64"]) == 0
    ran = [c for c in calls(repo) if c != "bazel query"]
    assert ran == [
        "bazel build //engine/src/core:core_test",
        "bazel test //engine/src/core:core_test",
        # The include check is the Mac's alone (its recipe's systems).
        "bazel test //engine/src/core:headers //engine/src/core:tidy",
        "build-module",
        "bazel test //engine/extension:sql_test //validation:validate_agg_test "
        "//validation:validate_dist_test //validation:validate_gram_test "
        "//validation:validate_linalg_test //validation:validate_preprocessing_test",
        "bazel test //tests/a:test_a",
    ]
    assert not (repo / ".git" / "sqlearn-checks" / "passes").exists()
    out = capfd.readouterr().out
    assert "recorded" not in out
    for each in _loop.LINUX_STAGES:
        assert "passed" in row(out, each.name)


def test_the_windows_machine_runs_engine_and_python(repo, monkeypatch):
    """``just loop --platform windows-arm64`` runs the compile, the C++ and
    the Python tests alone."""
    monkeypatch.setattr(_command, "system", lambda: "windows")
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.chdir(repo)
    assert _loop.cli(["--platform", "windows-arm64"]) == 0
    ran = [c for c in calls(repo) if c != "bazel query"]
    assert ran == [
        "bazel build //engine/src/core:core_test",
        "bazel test //engine/src/core:core_test",
        "bazel test //tests/a:test_a",
    ]


def test_a_failing_machine_stage_gives_its_code(repo, monkeypatch):
    """A stage failing in the machine stops it, and its code is the run's."""
    monkeypatch.setattr(_command, "system", lambda: "linux")
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.chdir(repo)
    (repo / "fails").write_text("build-module\n")
    assert _loop.cli(["--platform", "linux-arm64"]) == 4
    assert "bazel test //tests/a:test_a" not in calls(repo)


def test_a_dry_machine_loop_lists_its_stages(repo, capfd, monkeypatch):
    """dry=yes in the machine lists its stages alone, and runs nothing."""
    monkeypatch.setattr(_command, "system", lambda: "windows")
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.chdir(repo)
    assert _loop.cli(["--platform", "windows-arm64"]) == 0
    assert calls(repo) == []
    out = capfd.readouterr().out
    for each in _loop.WINDOWS_STAGES:
        assert "would run" in row(out, each.name)
    assert "clang-tidy" not in out


@pytest.mark.parametrize(
    ("words", "system"),
    [
        (["--platform"], "linux"),
        (["--platform", "macos"], "macos"),
        (["--platform", "plan9"], "linux"),
        (["--platform", "linux-arm64"], "macos"),
        (["--platform", "windows-arm64"], "linux"),
        (["--platform", "linux-arm64", "deep"], "linux"),
    ],
)
def test_a_platform_not_this_machines_is_refused(
    repo, capfd, monkeypatch, words, system
):
    """A platform word missing, unknown, the Mac's, another machine's, or
    followed by more words runs nothing, with a Fix: line."""
    monkeypatch.setattr(_command, "system", lambda: system)
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.chdir(repo)
    assert _loop.cli(words) == _command.REFUSED
    assert calls(repo) == []
    assert "Fix:" in capfd.readouterr().err


@pytest.fixture
def machines(monkeypatch):
    """The two machines stand in: each logs its run into ``calls.log`` as
    ``<platform> <words>`` and returns the code ``codes`` gives it (0 by
    default); Windows logs the tree of the snapshot it was given, and a
    machine named in ``edits`` appends a line to that file while it runs."""
    codes = {"linux-arm64": 0, "windows-arm64": 0}
    edits: dict[str, Path] = {}
    seen: dict[str, object] = {}

    def fake(platform):
        def run_words(root, words, *, options=(), dry=False, snapshot=None):
            with (root / "calls.log").open("a") as log:
                log.write(f"{platform}{' dry' if dry else ''} {' '.join(words)}\n")
            if dry:
                return 0
            if snapshot is not None:
                seen["snapshot"] = _passes.commit_tree(root, snapshot)
            if platform in edits:
                with edits[platform].open("a") as edited:
                    edited.write("# edited\n")
            return codes[platform]

        return run_words

    monkeypatch.setattr(_linux_vm, "run_words", fake("linux-arm64"))
    monkeypatch.setattr(_windows_vm, "run_words", fake("windows-arm64"))
    return {"codes": codes, "edits": edits, "seen": seen}


def ran_machines(root):
    """Return the machines' runs, in order, among what ran."""
    return [c for c in calls(root) if c.startswith(("linux-arm64", "windows-arm64"))]


def test_linux_runs_after_the_mac_and_records(repo, machines, capfd):
    """Every Mac stage passed and macOS is recorded: then the Linux machine
    runs its platform's stages (``machine_words``), and its pass is recorded
    for the same content."""
    assert _loop.drive(repo, dry=False) == 0
    ran = calls(repo)
    first = ran.index("linux-arm64 loop --platform linux-arm64")
    assert ran[first - 1].startswith("bazel test //:docs_test")
    tree = _passes.working_tree(repo)
    assert "linux-arm64" in _passes.passed(repo, tree)
    assert f"recorded: {tree} passed on linux-arm64" in capfd.readouterr().out


def test_windows_runs_after_linux_and_records(repo, machines):
    """Windows runs after Linux, carrying the snapshot of the content the
    Mac keyed, and the tree is recorded as passed on all three."""
    assert _loop.drive(repo, dry=False) == 0
    assert ran_machines(repo) == [
        "linux-arm64 loop --platform linux-arm64",
        "windows-arm64 loop --platform windows-arm64",
    ]
    tree = _passes.working_tree(repo)
    assert machines["seen"]["snapshot"] == tree
    assert _passes.passed(repo, tree) == {"macos", "linux-arm64", "windows-arm64"}


@pytest.mark.parametrize(
    ("down", "code", "kept", "missing"),
    [
        ("linux-arm64", 125, {"macos"}, ["linux-arm64", "windows-arm64"]),
        ("windows-arm64", 255, {"macos", "linux-arm64"}, ["windows-arm64"]),
    ],
)
def test_a_machine_down_fails_the_loop_and_names_it(
    repo, machines, capfd, down, code, kept, missing
):
    """A machine down (125, 255) is not passed: nothing is recorded for it,
    the platforms that passed stay recorded, the loop stops there and fails
    with the machine's code, naming each platform not passed, with a Fix:
    line (decision 2)."""
    machines["codes"][down] = code
    assert _loop.drive(repo, dry=False) == code
    tree = _passes.working_tree(repo)
    assert _passes.passed(repo, tree) == kept
    if down == "linux-arm64":
        assert ran_machines(repo) == ["linux-arm64 loop --platform linux-arm64"]
    err = capfd.readouterr().err
    assert f"not passed: {', '.join(missing)}" in err
    assert "Fix:" in err


def test_a_mac_failure_starts_no_machine(repo, machines, capfd):
    """A Mac stage fails: no machine is started, nothing is recorded, and
    the loop's code is the stage's."""
    (repo.parent / "stand-in" / "test-fails").write_text("//tests/a:test_a\n")
    assert _loop.drive(repo, dry=False) == 3
    assert ran_machines(repo) == []
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()
    err = capfd.readouterr().err
    assert "not passed: macos, linux-arm64, windows-arm64" in err


def test_an_edit_during_the_linux_run_records_nothing_for_it(repo, machines, capfd):
    """The Linux machine reads the working files live: a file edited while
    it ran means its pass is not the keyed content's, so nothing is recorded
    for it, Windows does not run, and the loop fails saying why."""
    machines["edits"]["linux-arm64"] = repo / "notes.md"
    before = _passes.working_tree(repo)
    assert _loop.drive(repo, dry=False) == 1
    assert _passes.passed(repo, before) == {"macos"}
    assert ran_machines(repo) == ["linux-arm64 loop --platform linux-arm64"]
    err = capfd.readouterr().err
    assert "changed while linux-arm64 ran" in err
    assert "Fix: just loop" in err


@pytest.mark.parametrize("system", ["linux", "windows"])
def test_the_loop_inside_a_machine_refuses(repo, machines, capfd, monkeypatch, system):
    """``just loop`` without --platform inside a machine (or on any system
    but the Mac's) runs nothing and starts no machine: the Mac drives them.
    It refuses with a Fix: line."""
    monkeypatch.setattr(_command, "system", lambda: system)
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.chdir(repo)
    assert _loop.cli([]) == _command.REFUSED
    assert calls(repo) == []
    assert "Fix:" in capfd.readouterr().err


def test_a_dry_loop_lists_every_platforms_stages(repo, machines, capfd, monkeypatch):
    """dry=yes lists the Mac's stages, then each machine's and what the
    machine would run, and starts nothing."""
    monkeypatch.setattr(_command, "proved", lambda *_: True)
    monkeypatch.setenv("SQ_DRY", "yes")
    monkeypatch.chdir(repo)
    assert _loop.cli([]) == 0
    assert calls(repo) == [
        "linux-arm64 dry loop --platform linux-arm64",
        "windows-arm64 dry loop --platform windows-arm64",
    ]
    out = capfd.readouterr().out
    for title in ("just loop", "just loop --platform linux-arm64"):
        assert title in out
    assert "just loop --platform windows-arm64" in out
    assert _passes.passed(repo, _passes.working_tree(repo)) == frozenset()


def test_the_loop_imports_where_fcntl_is_missing():
    """Windows has no ``fcntl``, which the Linux machine's lock uses: the
    loop's module imports there all the same, so ``just loop --platform
    windows-arm64`` runs (the machines' modules are the Mac's alone)."""
    code = (
        "import sys; sys.modules['fcntl'] = None; "
        "from validation import _loop; "
        "assert 'validation._linux_vm' not in sys.modules"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=HOME,
        env={**os.environ, "PYTHONPATH": str(HOME)},
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
