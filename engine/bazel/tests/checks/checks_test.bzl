"""The cases of sq_checks (engine/bazel/checks.bzl).

- `sq_check_plan_test(name)`: the plan of a package's files, a pure
  function, as data: a package with files in two directories gets a test of
  a kind in each; a directory with no file of a kind gets none of it (no
  format and no lint for a directory of text alone); every file is
  spelt; docstrings take the `.py` files under the repository's src/ alone;
  the package's own folder is `""`; and the names, `<kind>_<dir>`
  with each `/` a `_`, `<kind>` for the package's own folder.
- `sq_checks_observed(name)`: after `sq_checks()` in the same BUILD file,
  a JSON file of each test the macro made, its tags and its arguments,
  which a test compares with what the fixture's files ask for
  (fixture/BUILD.bazel, macro_test.py).
"""

load("@bazel_skylib//lib:unittest.bzl", "asserts", "unittest")
load("@bazel_skylib//rules:write_file.bzl", "write_file")
load("//engine/bazel:checks.bzl", "sq_check_name", "sq_check_plan")

def _plan_impl(ctx):
    env = unittest.begin(ctx)
    plan = sq_check_plan([
        "BUILD.bazel",
        "a/x.py",
        "a/y.md",
        "b/z.txt",
        "c/d/e.cpp",
        "c/d/CMakeLists.txt",
    ])
    asserts.equals(env, ["", "a", "b", "c/d"], sorted(plan))
    asserts.equals(env, (["BUILD.bazel"], ["bazel"]), plan[""]["format"])
    asserts.equals(env, (["BUILD.bazel"], ["bazel"]), plan[""]["lint"])
    asserts.equals(env, (["a/x.py", "a/y.md"], ["python", "markdown"]), plan["a"]["format"])
    asserts.equals(env, (["a/x.py", "a/y.md"], ["python", "markdown"]), plan["a"]["lint"])
    asserts.equals(env, ["a/x.py", "a/y.md"], plan["a"]["spelling"][0])

    # A directory of text alone: spelt, never formatted or linted.
    asserts.equals(env, ["spelling"], sorted(plan["b"]))
    asserts.equals(env, ["b/z.txt"], plan["b"]["spelling"][0])

    # C++ and CMake are formatted, never linted here (clang-tidy is task 4's).
    asserts.equals(env, ["format", "spelling"], sorted(plan["c/d"]))
    asserts.equals(env, (["c/d/CMakeLists.txt", "c/d/e.cpp"], ["cmake", "cxx"]), plan["c/d"]["format"])

    # Docstrings: the .py files under src/ of the repository alone.
    plan = sq_check_plan(["src/pkg/a.py", "src/pkg/b.pyi", "tools/c.py"])
    asserts.equals(env, (["src/pkg/a.py"], ["python"]), plan["src/pkg"]["docstrings"])
    asserts.false(env, "docstrings" in plan["tools"])
    plan = sq_check_plan(["src/a.py"], package = "engine")
    asserts.false(env, "docstrings" in plan["src"])
    asserts.equals(env, "docstrings_src_sqlearn", sq_check_name("docstrings", "src/sqlearn"))

    asserts.equals(env, "format", sq_check_name("format", ""))
    asserts.equals(env, "lint_docs_adr", sq_check_name("lint", "docs/adr"))
    asserts.equals(env, "spelling_.github_workflows", sq_check_name("spelling", ".github/workflows"))
    return unittest.end(env)

sq_check_plan_test = unittest.make(_plan_impl)

def sq_checks_observed(name):
    """Write a JSON file of each test sq_checks made in this package.

    Each with its tags and arguments.

    Args:
        name: The file's target; the file is `<name>.json`.
    """
    found = {}
    for rule_name, rule in native.existing_rules().items():
        tags = list(rule.get("tags", []))
        if "check" in tags:
            found[rule_name] = {"args": list(rule.get("args", [])), "tags": sorted(tags)}
    write_file(
        name = name,
        out = name + ".json",
        content = [json.encode_indent(found, indent = "  ")],
        testonly = True,
        visibility = ["//engine/bazel/tests/checks:__pkg__"],
    )
