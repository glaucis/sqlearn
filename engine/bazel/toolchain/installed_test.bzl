"""Unit tests of sq_installed_problems (installed.bzl): the packages installed
under tools/.pixi set against those tools/pixi.lock names for this machine."""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")
load(":installed.bzl", "sq_installed_problems")

_BASE = "https://conda.anaconda.org/conda-forge/osx-arm64/"

_FIX = "Fix: bash tools/fetch.sh"

def _lock_line(package, extension = ".conda"):
    """Return a line of _locked(): the package's URL and a SHA-256."""
    return "{}{}{} {}".format(_BASE, package, extension, "0" * 64)

def _same_packages_impl(ctx):
    env = unittest.begin(ctx)
    locked = [
        _lock_line("clang-21.1.0-h1234_0"),
        _lock_line("bzip2-1.0.8-h4e30115_10", ".tar.bz2"),
    ]
    installed = ["bzip2-1.0.8-h4e30115_10.json", "clang-21.1.0-h1234_0.json"]
    asserts.equals(env, [], sq_installed_problems(locked, installed))
    return unittest.end(env)

same_packages_test = unittest.make(_same_packages_impl)

def _missing_package_impl(ctx):
    env = unittest.begin(ctx)
    locked = [
        _lock_line("clang-21.1.0-h1234_0"),
        _lock_line("bzip2-1.0.8-h4e30115_10", ".tar.bz2"),
    ]
    installed = ["bzip2-1.0.8-h4e30115_10.json"]
    problems = sq_installed_problems(locked, installed)
    asserts.equals(env, 2, len(problems))
    asserts.true(env, "clang-21.1.0-h1234_0" in "".join(problems[:1]), "the first line names the missing package: " + repr(problems))
    asserts.equals(env, [_FIX], problems[-1:])
    return unittest.end(env)

missing_package_test = unittest.make(_missing_package_impl)

def _extra_package_impl(ctx):
    env = unittest.begin(ctx)
    locked = [_lock_line("clang-21.1.0-h1234_0")]
    installed = ["clang-21.1.0-h1234_0.json", "zz-planted-0-0.json"]
    problems = sq_installed_problems(locked, installed)
    asserts.equals(env, 2, len(problems))
    asserts.true(env, "zz-planted-0-0" in "".join(problems[:1]), "the first line names the extra package: " + repr(problems))
    asserts.equals(env, [_FIX], problems[-1:])
    return unittest.end(env)

extra_package_test = unittest.make(_extra_package_impl)

def _rebuilt_package_impl(ctx):
    env = unittest.begin(ctx)
    locked = [_lock_line("clang-21.1.0-h1234_0")]
    installed = ["clang-21.1.0-h5678_1.json"]
    problems = sq_installed_problems(locked, installed)
    asserts.equals(env, 3, len(problems))
    text = "\n".join(problems[:-1])
    asserts.true(env, "clang-21.1.0-h1234_0" in text, "the locked build is named: " + repr(problems))
    asserts.true(env, "clang-21.1.0-h5678_1" in text, "the installed build is named: " + repr(problems))
    asserts.equals(env, [_FIX], problems[-1:])
    return unittest.end(env)

rebuilt_package_test = unittest.make(_rebuilt_package_impl)

def sq_installed_test_suite(name):
    """Declare the tests of sq_installed_problems, each by its own name, and a suite of them.

    Args:
        name: The suite's name.
    """
    tests = {
        "extra_package_test": extra_package_test,
        "missing_package_test": missing_package_test,
        "rebuilt_package_test": rebuilt_package_test,
        "same_packages_test": same_packages_test,
    }
    for test_name, rule in tests.items():
        rule(name = test_name, size = "small")
    native.test_suite(
        name = name,
        tests = [":" + test_name for test_name in tests],
    )
