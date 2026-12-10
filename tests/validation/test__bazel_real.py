"""The guards of the selections, on this checkout's own Bazel.

Each case asks the checkout's Bazel, on an output base of its own in the
test's folder (a Bazel test cannot ask the server that runs it, which holds
its lock until the test ends), about every package: every selection names a
test, each selection's sorting is its query, every check is in a type, and
``test python`` is every test of tests/ but those named. The cases of a
stand-in Bazel are ``test__bazel.py``.
"""

import os
import pwd
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from validation import _bazel

HOME = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """This checkout's Bazel on an output base of the test's own.

    Its install base is the test's too: the sandbox lets a test write its own
    folder alone, and Bazel locks the install base it reads. The checkout's
    repository cache serves the rule sets, so the first query fetches
    nothing; the home folder is the user's, where ``.bazelrc`` names it (a
    test's HOME is its own folder). The server is shut down after.
    """
    folder = tmp_path_factory.mktemp("real")
    base = folder / "output-base"
    install = folder / "install"
    home = pwd.getpwuid(os.getuid()).pw_dir
    program = folder / "bazel"
    program.write_text(
        "#!/usr/bin/env bash\n"
        f"HOME='{home}' exec '{HOME}/tools/bin/bazel' --output_base='{base}' "
        f"--install_base='{install}' --max_idle_secs=60 \"$@\"\n"
    )
    program.chmod(0o755)
    saved = os.environ.get("SQ_BAZEL")
    os.environ["SQ_BAZEL"] = str(program)
    yield program
    subprocess.run([str(program), "shutdown"], check=False, capture_output=True)
    if saved is None:
        del os.environ["SQ_BAZEL"]
    else:
        os.environ["SQ_BAZEL"] = saved


def query(expression: str) -> set[str]:
    """Return the labels the real Bazel's query finds."""
    return set(_bazel.query(HOME, expression))


@pytest.mark.parametrize("key", sorted(_bazel.SELECTIONS))
def test_every_selection_names_a_test(real, key):
    """No type is a tag misspelt, or a query that selects nothing here."""
    assert _bazel.labels(HOME, [_bazel.SELECTIONS[key]])


TWIN_SELECTIONS = [_bazel.python(v)[0] for v in _bazel.PYTHONS[1:]]


@pytest.fixture(scope="module")
def every_test(real) -> dict[str, list[str]]:
    """Every test of the checkout, with its tags, by one real query."""
    return _bazel.tagged(HOME, "tests(//...)")


@pytest.mark.parametrize(
    "selection",
    [*(_bazel.SELECTIONS[k] for k in sorted(_bazel.SELECTIONS)), *TWIN_SELECTIONS],
)
def test_each_selections_sorting_is_its_query(every_test, selection):
    """The Python test of a label (``holds``), on every test of the checkout,
    names exactly what the selection's own query names: the one query a
    command asks cannot drift from SELECTIONS."""
    held = {label for label, tags in every_test.items() if selection.holds(label, tags)}
    assert sorted(held ^ query(selection.query)) == []


def test_every_check_is_in_a_type(real):
    """A new kind of check cannot be left out of the command that runs it:
    ``just check local all``, or ``build docs`` and ``validate <area>``,
    whose tests are checks too."""
    checks = query('attr(tags, "\\bcheck\\b", tests(//...))')
    chosen = [s.query for s in _bazel.SELECTIONS.values() if not s.build_only]
    covered = query(" + ".join(f"({q})" for q in chosen))
    assert sorted(checks - covered) == []


def test_the_python_tests_are_every_test_of_tests_but_those_named(real):
    """``test python`` and the full tier's twins are ``tests(//tests/...)``,
    less the exclusions, each with its reason."""
    python = query(_bazel.SELECTIONS["test", "python"].query)
    twins = query(_bazel.TWINS)
    every = query("tests(//tests/...)")
    excluded = set(_bazel.PYTHON_EXCLUDED)
    assert all(_bazel.PYTHON_EXCLUDED.values())
    assert sorted(excluded - every) == [], "an exclusion that is no test"
    assert sorted(excluded & python) == [], "an exclusion that test python runs"
    assert sorted((python | twins) ^ (every - excluded)) == []
