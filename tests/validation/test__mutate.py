"""Mutation testing of our C++: the survivors Mull reports, the ones
engine/mull.yml keeps with a reason, and the verdict between them."""

import json
import re
from pathlib import Path

import pytest

from validation import _mutate

ENGINE = Path("/e/engine")

REPO = Path(__file__).resolve().parents[2]

PROGRAMS = (Path("/bin/test_core"), Path("/bin/test_raw"))
"""Two groups' programs, as //engine:mutate_test gives them."""


def _mutant(path: str, line: int, column: int, mutator: str, status: str):
    """Return one mutant as Mull's Elements report writes it."""
    return {
        "id": f"{mutator}:{path}:{line}:{column}:{line}:{column + 1}",
        "mutatorName": mutator,
        "location": {"start": {"line": line, "column": column}},
        "status": status,
    }


def test_a_survivor_is_a_mutant_no_test_killed():
    """Survived and NoCoverage are survivors, named by the path under engine/,
    the line, the column and the mutator; a killed mutant or one that timed
    out is not."""
    a = str(ENGINE / "src/core/a.cpp")
    b = str(ENGINE / "src/raw/b.hpp")
    report = {
        "files": {
            a: {
                "mutants": [
                    _mutant(a, 3, 7, "cxx_add_to_sub", "Survived"),
                    _mutant(a, 4, 1, "cxx_eq_to_ne", "Killed"),
                    _mutant(a, 5, 2, "cxx_lt_to_le", "Timeout"),
                ]
            },
            b: {"mutants": [_mutant(b, 9, 4, "cxx_remove_void_call", "NoCoverage")]},
        }
    }
    assert _mutate.survivors(report, ENGINE) == {
        "src/core/a.cpp:3:7:cxx_add_to_sub",
        "src/raw/b.hpp:9:4:cxx_remove_void_call",
    }


def test_the_recorded_survivors_are_read_with_their_reasons():
    """Each entry of mull.yml's survivors list, its mutant and its reason."""
    text = (
        "mutators:\n  - cxx_all\n"
        "# survivors: a comment, never an entry\n"
        "survivors:\n"
        "  - mutant: src/core/a.cpp:3:7:cxx_add_to_sub\n"
        "    reason: the sum is never read\n"
        "  - mutant: src/raw/b.hpp:9:4:cxx_remove_void_call\n"
        "    reason: a hint to the allocator, with no effect a test can see\n"
    )
    assert _mutate.recorded(text) == {
        "src/core/a.cpp:3:7:cxx_add_to_sub": "the sum is never read",
        "src/raw/b.hpp:9:4:cxx_remove_void_call": (
            "a hint to the allocator, with no effect a test can see"
        ),
    }
    assert _mutate.recorded("survivors: []\n") == {}


@pytest.mark.parametrize(
    "text",
    [
        "survivors:\n  - mutant: src/a.cpp:1:1:cxx_add_to_sub\n",
        "survivors:\n  - mutant: src/a.cpp:1:1:cxx_add_to_sub\n    reason:\n",
        "survivors:\n  - mutant: src/a.cpp:1:1:x\n    reason: r\n"
        "  - mutant: src/a.cpp:1:1:x\n    reason: again\n",
        "survivors:\n  - src/a.cpp:1:1:x\n",
        "mutators:\n  - cxx_all\n",
    ],
    ids=["no reason", "empty reason", "twice", "not an entry", "no list"],
)
def test_an_entry_without_its_reason_is_refused(text):
    """A mutant kept with no reason, twice, a line that is no entry, or a
    config without the list: each is refused, naming the fix."""
    with pytest.raises(ValueError, match="Fix:"):
        _mutate.recorded(text)


def test_the_verdict_names_unrecorded_survivors_and_stale_entries():
    """A survivor with no entry fails; so does an entry whose mutant no
    longer survives (the code or the tests changed), so the list stays true."""
    found = {"a:1:1:m", "b:2:2:m"}
    kept = {"b:2:2:m": "why", "c:3:3:m": "why"}
    assert _mutate.verdict(found, kept) == (["a:1:1:m"], ["c:3:3:m"])
    assert _mutate.verdict({"b:2:2:m"}, {"b:2:2:m": "why"}) == ([], [])


def test_mull_leaves_out_only_the_bindings():
    """engine/mull.yml mutates every source of engine/src but the bindings,
    which are built only in the wheel and run from Python, so no group's
    code escapes Mull."""
    text = (REPO / "engine" / "mull.yml").read_text()
    block = re.search(r"^excludePaths:\n((?:  .*\n)+)", text, re.MULTILINE)
    assert block is not None
    paths = [
        line.strip().removeprefix("- ").strip('"')
        for line in block.group(1).splitlines()
        if line.strip().startswith("- ")
    ]
    assert paths == [".*/engine/src/bindings/.*"]


def test_a_mutant_outside_the_engine_is_refused_with_a_fix():
    """A report naming a file outside engine/ gives a Fix line, not a bare
    ValueError from the path arithmetic."""
    other = "/elsewhere/x.cpp"
    report = {"files": {other: {"mutants": [_mutant(other, 1, 1, "m", "Survived")]}}}
    with pytest.raises(ValueError, match="Fix:"):
        _mutate.survivors(report, ENGINE)


def _tool(path: Path, body: str) -> None:
    """Write `body` as the shell program `path`, a stand-in for one of Mull's."""
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _reporter(path: Path, engine: Path, out: Path) -> None:
    """Write a stand-in mull-reporter that writes `out`: one killed mutant
    of a source under `engine`, so the run built a mutant and none survives."""
    source = str(engine.resolve() / "src" / "core" / "a.cpp")
    report = {"files": {source: {"mutants": [_mutant(source, 1, 1, "m", "Killed")]}}}
    data = path.with_suffix(".json")
    data.write_text(json.dumps(report))
    _tool(path, f'cp "{data}" "{out}"')


def test_a_mutant_run_gets_ten_seconds_before_it_times_out(tmp_path, monkeypatch):
    """Mull's own limit is ten baseline runs, under half a second for our
    programs, so a stall on a busy machine timed out a mutant that can only
    survive and its mull.yml entry was called stale. Each program's run asks
    for a floor of ten seconds."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls.txt"
    _tool(tools / "mull-runner", f'echo "$@" >> "{calls}"')
    out = tmp_path / "out"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    assert _mutate.run(engine, tools, PROGRAMS, out) == 0
    runs = [line.split() for line in calls.read_text().splitlines()]
    assert [Path(run[-1]).name for run in runs] == ["test_core", "test_raw"]
    for run in runs:
        assert "--minimum-timeout" in run
        assert run[run.index("--minimum-timeout") + 1] == "10000"


def test_the_programs_given_are_run_with_the_mull_yml_the_runfiles_lead_to(
    tmp_path, monkeypatch
):
    """Under Bazel (//engine:mutate_test), the programs are given by path with
    --programs, mull-runner by its own path, and the engine is the one
    engine/mull.yml leads to from the working folder (Bazel's runfiles link
    it to the checkout); the report goes to the test's kept outputs, never
    into the checkout."""
    checkout = tmp_path / "checkout"
    (checkout / "engine").mkdir(parents=True)
    (checkout / "engine" / "mull.yml").write_text("survivors: []\n")
    runfiles = tmp_path / "runfiles"
    (runfiles / "engine").mkdir(parents=True)
    (runfiles / "engine" / "mull.yml").symlink_to(checkout / "engine" / "mull.yml")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls.txt"
    _tool(tools / "mull-runner", f'echo "MULL_CONFIG=$MULL_CONFIG $*" >> "{calls}"')
    kept = tmp_path / "kept"
    kept.mkdir()
    _reporter(
        tools / "mull-reporter", checkout / "engine", kept / "mull" / "engine.json"
    )
    programs = [tmp_path / "bin" / "test_core", tmp_path / "bin" / "test_raw"]
    monkeypatch.chdir(runfiles)
    monkeypatch.setenv("TEST_UNDECLARED_OUTPUTS_DIR", str(kept))
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    argv = [str(tools / "mull-runner"), "--programs", *map(str, programs)]
    assert _mutate.cli(argv) == 0
    runs = [line.split() for line in calls.read_text().splitlines()]
    assert [run[-1] for run in runs] == [str(p) for p in programs]
    config = (checkout / "engine" / "mull.yml").resolve()
    assert {run[0] for run in runs} == {f"MULL_CONFIG={config}"}
    for run in runs:
        assert run[run.index("--report-dir") + 1] == str(kept / "mull")
    assert not (checkout / "engine" / "build").exists()


def test_the_programs_never_see_bazels_test_protocol(tmp_path, monkeypatch):
    """Under Bazel the test's environment names one premature-exit file, one
    XML report and the shards, which Catch2 reads when BAZEL_TEST is set:
    mull-runner's parallel runs of a program then race on that one file
    ("Error when removing the exit guard file") and a mutant that survives is
    called killed at random. mull-runner, and so each program, runs without
    them."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    seen = tmp_path / "env.txt"
    _tool(tools / "mull-runner", f'env > "{seen}"')
    out = tmp_path / "out"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    protocol = {
        "BAZEL_TEST": "1",
        "TEST_PREMATURE_EXIT_FILE": "/t/exit",
        "XML_OUTPUT_FILE": "/t/test.xml",
        "TEST_SHARD_INDEX": "0",
        "TEST_TOTAL_SHARDS": "1",
        "TEST_SHARD_STATUS_FILE": "/t/shard",
        "TESTBRIDGE_TEST_ONLY": "[raw]",
    }
    for name, value in protocol.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SQ_KEPT", "yes")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    assert _mutate.run(engine, tools, PROGRAMS, out) == 0
    names = {line.split("=", 1)[0] for line in seen.read_text().splitlines()}
    assert not names & protocol.keys()
    assert {"SQ_KEPT", "MULL_CONFIG"} <= names


def test_under_bazel_the_fix_names_the_report_where_bazel_keeps_it(
    tmp_path, monkeypatch, capsys
):
    """The test's kept outputs are read in bazel-testlogs once it ends, not
    in the sandbox it ran in: a survivor's Fix: line names the report there."""
    checkout = tmp_path / "checkout"
    (checkout / "engine").mkdir(parents=True)
    (checkout / "engine" / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    _tool(tools / "mull-runner", "true")
    kept = tmp_path / "sandbox" / "test.outputs"
    (kept / "mull").mkdir(parents=True)
    source = checkout / "engine" / "src" / "core" / "a.cpp"
    report = {
        "files": {
            str(source): {
                "mutants": [_mutant(str(source), 3, 7, "cxx_add_to_sub", "Survived")]
            }
        }
    }
    (kept / "report.json").write_text(json.dumps(report))
    _tool(
        tools / "mull-reporter",
        f'cp "{kept}/report.json" "{kept}/mull/engine.json"',
    )
    monkeypatch.chdir(checkout)
    monkeypatch.setenv("TEST_UNDECLARED_OUTPUTS_DIR", str(kept))
    monkeypatch.setenv("TEST_TARGET", "//engine:mutate_test")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    argv = [str(tools / "mull-runner"), "--programs", str(tmp_path / "test_core")]
    assert _mutate.cli(argv) == 1
    err = capsys.readouterr().err
    assert "src/core/a.cpp:3:7:cxx_add_to_sub" in err
    assert (
        "the report is bazel-testlogs/engine/mutate_test/test.outputs/mull/engine.html"
        in err
    )


def test_a_run_that_built_no_mutant_fails(tmp_path, monkeypatch, capsys):
    """A report of no mutant at all means the plugin was not on the line, did
    not find mull.yml, or its paths matched nothing: with no survivors kept,
    that run would otherwise pass. It fails, saying where to look."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    _tool(tools / "mull-runner", "true")
    out = tmp_path / "out"
    report = out / "engine.json"
    _tool(tools / "mull-reporter", f'echo \'{{"files": {{}}}}\' > "{report}"')
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    assert _mutate.run(engine, tools, PROGRAMS, out) == 1
    err = capsys.readouterr().err
    assert "no mutant" in err
    assert "Fix:" in err
    assert "MULL_CONFIG" in err
    assert "includePaths" in err
    assert "-fpass-plugin" in err


def test_outside_bazel_the_programs_report_leaves_no_folder(tmp_path, monkeypatch):
    """With --programs and no Bazel to keep the report, it goes to a
    temporary folder that is removed when the run ends (ADR 0082)."""
    checkout = tmp_path / "checkout"
    (checkout / "engine").mkdir(parents=True)
    (checkout / "engine" / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls.txt"
    _tool(tools / "mull-runner", f'echo "$@" >> "{calls}"')
    source = str((checkout / "engine").resolve() / "src" / "core" / "a.cpp")
    data = tmp_path / "report.json"
    data.write_text(
        json.dumps(
            {"files": {source: {"mutants": [_mutant(source, 1, 1, "m", "Killed")]}}}
        )
    )
    _tool(
        tools / "mull-reporter",
        f'for last; do :; done; cp "{data}" "$(dirname "$last")/engine.json"',
    )
    monkeypatch.chdir(checkout)
    monkeypatch.delenv("TEST_UNDECLARED_OUTPUTS_DIR", raising=False)
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    argv = [str(tools / "mull-runner"), "--programs", str(tmp_path / "test_core")]
    assert _mutate.cli(argv) == 0
    run = calls.read_text().split()
    folder = Path(run[run.index("--report-dir") + 1])
    assert not folder.exists()
    assert not folder.parent.exists()


def test_the_command_needs_the_programs(tmp_path):
    """There is no default build to take the programs from: they are given
    with --programs, or the command refuses to run."""
    with pytest.raises(SystemExit):
        _mutate.cli([str(tmp_path / "mull-runner")])


def test_mull_yml_mutates_our_groups_and_keeps_its_survivors():
    """Mull's config takes engine/src/ and keeps the list of survivors
    validation._mutate reads (the bindings left out:
    test_mull_leaves_out_only_the_bindings)."""
    text = (REPO / "engine" / "mull.yml").read_text()
    block = re.search(r"^includePaths:\n((?:  .*\n)+)", text, re.MULTILINE)
    assert block is not None
    assert [line.strip() for line in block.group(1).splitlines()] == [
        '- ".*/engine/src/.*"'
    ]
    assert re.search(r"^survivors:", text, re.MULTILINE)


def test_a_run_judges_only_the_mutants_and_entries_of_its_scope(
    tmp_path, monkeypatch, capsys
):
    """A program linking DuckDB carries the mutants of every group it links:
    with --scope a run judges only the mutants and the mull.yml entries under
    those folders, so another group's survivor fails no run of this scope and
    its entry is no stale one here."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text(
        'includePaths:\n  - ".*/engine/src/.*"\n'
        "survivors:\n"
        "  - mutant: src/core/a.cpp:3:7:cxx_add_to_sub\n"
        "    reason: judged by the core run\n"
    )
    tools = tmp_path / "tools"
    tools.mkdir()
    _tool(tools / "mull-runner", "true")
    out = tmp_path / "out"
    inside = str(engine.resolve() / "src" / "compose" / "learn.cpp")
    outside = str(engine.resolve() / "src" / "agg" / "agg.cpp")
    report = {
        "files": {
            inside: {"mutants": [_mutant(inside, 5, 2, "cxx_eq_to_ne", "Killed")]},
            outside: {
                "mutants": [_mutant(outside, 9, 4, "cxx_add_to_sub", "Survived")]
            },
        }
    }
    data = tmp_path / "report.json"
    data.write_text(json.dumps(report))
    _tool(tools / "mull-reporter", f'cp "{data}" "{out}/engine.json"')
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    assert _mutate.run(engine, tools, PROGRAMS, out, scope=["src/compose"]) == 0
    said = capsys.readouterr().out
    assert "mutants: 1 (of 2 in the report" in said
    assert _mutate.run(engine, tools, PROGRAMS, out) == 1
    err = capsys.readouterr().err
    assert "src/agg/agg.cpp:9:4:cxx_add_to_sub" in err
    assert "src/core/a.cpp:3:7:cxx_add_to_sub" in err


def test_the_programs_share_one_cache_made_for_the_run(tmp_path, monkeypatch):
    """The compositor's program takes about 40 seconds a run: the programs
    share one cache of results, so it runs only the mutants the cheap
    programs before it left alive. The cache is made for the run and removed
    before the report, so no result outlives it."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls.txt"
    out = tmp_path / "out"
    _tool(
        tools / "mull-runner",
        f'echo "$@" >> "{calls}"; for a; do [ "$p" = --cache-path ] && touch "$a"; '
        'p="$a"; done',
    )
    seen = tmp_path / "seen.txt"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    reporter = (tools / "mull-reporter").read_text()
    _tool(
        tools / "mull-reporter",
        f'ls "{out}" > "{seen}"\n' + reporter.split("\n", 1)[1],
    )
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    old = out / "cache.sqlite"
    out.mkdir()
    old.write_text("an earlier run's results")
    assert _mutate.run(engine, tools, PROGRAMS, out) == 0
    runs = [line.split() for line in calls.read_text().splitlines()]
    caches = {run[run.index("--cache-path") + 1] for run in runs}
    assert caches == {str(out / "cache.sqlite")}
    assert all("--no-cache" not in run for run in runs)
    assert "cache.sqlite" not in seen.read_text().split()
    assert not old.exists()


def test_a_program_linking_the_sanitized_duckdb_runs_with_its_options(
    tmp_path, monkeypatch
):
    """Under Mull the programs linking DuckDB link the sanitized DuckDB, our
    mutated objects no sanitizer: a container they grow is never annotated,
    so AddressSanitizer's container-overflow check is off; and their run
    without mutants (about 40 seconds for the compositor's) gets half an hour,
    not Mull's few seconds."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    seen = tmp_path / "env.txt"
    calls = tmp_path / "calls.txt"
    _tool(tools / "mull-runner", f'env > "{seen}"; echo "$@" >> "{calls}"')
    out = tmp_path / "out"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    assert _mutate.run(engine, tools, PROGRAMS, out) == 0
    assert "ASAN_OPTIONS=detect_container_overflow=0" in seen.read_text().splitlines()
    for run in (line.split() for line in calls.read_text().splitlines()):
        assert run[run.index("--timeout") + 1] == "1800000"


def test_a_program_may_run_one_pass_of_its_tests(tmp_path, monkeypatch):
    """The compositor's program spends four fifths of its run in its `[slow]`
    tests: given as `<path>::<Catch2 test spec>` it runs those tests alone,
    so its quick tests run on every mutant first and the slow ones only on
    the mutants they left alive; a plain path runs every test."""
    assert _mutate.split_program("/bin/test_core") == (Path("/bin/test_core"), [])
    assert _mutate.split_program("/bin/test_compose::~[slow]") == (
        Path("/bin/test_compose"),
        ["~[slow]"],
    )
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text("survivors: []\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    calls = tmp_path / "calls.txt"
    _tool(tools / "mull-runner", f'echo "$@" >> "{calls}"')
    out = tmp_path / "out"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    programs = [
        "/bin/test_core",
        "/bin/test_compose::~[slow]",
        "/bin/test_compose::[slow]",
    ]
    assert _mutate.run(engine, tools, programs, out) == 0
    runs = [line.split() for line in calls.read_text().splitlines()]
    assert runs[0][-1] == "/bin/test_core"
    assert [run[-2:] for run in runs[1:]] == [
        ["/bin/test_compose", "~[slow]"],
        ["/bin/test_compose", "[slow]"],
    ]


def test_a_run_of_a_scope_runs_only_its_mutants(tmp_path, monkeypatch):
    """mull-runner filters the mutants built into a program by its config's
    includePaths again when it runs them: a run of a scope gives it a copy of
    mull.yml whose includePaths are the scope's folders, so the mutants of
    the other groups a program links are never run."""
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "mull.yml").write_text(
        'mutators:\n  - cxx_all\nincludePaths:\n  - ".*/engine/src/.*"\n'
        'excludePaths:\n  - ".*/engine/src/bindings/.*"\nsurvivors: []\n'
    )
    tools = tmp_path / "tools"
    tools.mkdir()
    seen = tmp_path / "config.txt"
    _tool(tools / "mull-runner", f'cat "$MULL_CONFIG" > "{seen}"')
    out = tmp_path / "out"
    _reporter(tools / "mull-reporter", engine, out / "engine.json")
    monkeypatch.setattr(_mutate._llvm, "root", lambda: tmp_path)
    scope = ["src/core", "src/raw/", "src/compose/apply.cpp"]
    assert _mutate.run(engine, tools, PROGRAMS, out, scope=scope) == 0
    text = seen.read_text()
    assert (
        'includePaths:\n  - ".*/engine/src/core/.*"\n  - ".*/engine/src/raw/.*"\n'
        '  - ".*/engine/src/compose/apply[.]cpp"\nexcludePaths:\n' in text
    )
    assert _mutate.in_scope("src/compose/apply.cpp:3:7:m", scope)
    assert not _mutate.in_scope("src/compose/apply.cppm:3:7:m", scope)
    assert not _mutate.in_scope("src/compose/learn.cpp:3:7:m", scope)
    assert "survivors: []" in text
    (engine / "mull.yml").write_text("survivors: []\n")
    assert _mutate.run(engine, tools, PROGRAMS, out, scope=["src/core"]) == 1


@pytest.mark.parametrize("reason", ["tried: a step", "a mix # of hashes", "the cause:"])
def test_a_reason_yaml_would_not_read_as_text_is_refused(reason):
    """Mull reads mull.yml as YAML: a reason holding ': ' or ' #' is no plain
    text there, so Mull fails to read the file and runs with its defaults
    (every path, every mutator) while the survivors list still reads. The
    list refuses such a reason with a Fix: line."""
    text = f"survivors:\n  - mutant: src/core/a.cpp:3:7:m\n    reason: {reason}\n"
    with pytest.raises(ValueError, match="Fix:"):
        _mutate.recorded(text)


def test_mull_yml_reads_as_yaml_mull_can_parse():
    """Every reason of engine/mull.yml is plain YAML text."""
    _mutate.recorded((REPO / "engine" / "mull.yml").read_text())
