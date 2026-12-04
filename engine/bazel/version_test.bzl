"""Analysis tests of the flag //engine:version's one reader, sq_version
(engine/bazel/identity.bzl): a normalised PEP 440 version, as setuptools-scm
writes it, is carried as it is; a typo fails at analysis, with a Fix: line.
Each reads //engine:version_file, the smallest of the flag's readers, under
the version its rule sets (a target of no compile, so its folder of its own
costs nothing).

- `sq_version_accepted_test(name)`: setuptools-scm's form of a development
  version, written to the file as it is.
- `sq_version_refused_test(name, version)`: one of the refused shapes, named
  by `version`; the rule of each is fixed, as analysistest's settings are.
"""

load("@bazel_skylib//lib:unittest.bzl", "analysistest", "asserts")

_FLAG = str(Label("//engine:version"))
_TARGET = Label("//engine:version_file")

# A development version as setuptools-scm normalises it.
_SCM = "0.1.dev1249+g17e69f8a9.d20261204"

def _accepted_impl(ctx):
    env = analysistest.begin(ctx)
    writes = [a for a in analysistest.target_actions(env) if a.mnemonic == "FileWrite"]
    asserts.equals(env, 1, len(writes), "the version file's writes")
    if writes:
        asserts.equals(env, _SCM + "\n", writes[0].content)
    return analysistest.end(env)

_accepted_test = analysistest.make(_accepted_impl, config_settings = {_FLAG: _SCM})

def _refused_impl(ctx):
    env = analysistest.begin(ctx)
    asserts.expect_failure(env, "is no version sqlearn's build can carry")
    asserts.expect_failure(env, "Fix:")
    return analysistest.end(env)

# The refused shapes: an upper-case letter, a first character that is no
# digit (a "v" before the number), and a character outside PEP 440's
# normalised form.
_upper_case_test = analysistest.make(_refused_impl, expect_failure = True, config_settings = {_FLAG: "0.1.Dev1"})
_leading_letter_test = analysistest.make(_refused_impl, expect_failure = True, config_settings = {_FLAG: "v1.0"})
_hyphen_test = analysistest.make(_refused_impl, expect_failure = True, config_settings = {_FLAG: "1-2"})

_REFUSED = {
    "hyphen": _hyphen_test,
    "leading_letter": _leading_letter_test,
    "upper_case": _upper_case_test,
}

def sq_version_accepted_test(name):
    """Hold that setuptools-scm's normalised version is written as it is.

    Args:
        name: The test's name.
    """
    _accepted_test(name = name, target_under_test = _TARGET)

def sq_version_refused_test(name, version):
    """Hold that a version of the shape `version` fails at analysis.

    Args:
        name: The test's name.
        version: One of upper_case, leading_letter, hyphen.
    """
    _REFUSED[version](name = name, target_under_test = _TARGET)
