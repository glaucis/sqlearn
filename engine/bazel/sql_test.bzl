"""sq_sql_tests: one Bazel test a SQL test file (docs/specs/bazel.md), where
CTest's one sqllogic test runs them all (engine/sqllogic/CMakeLists.txt), so
an edit to one file reruns that file's test alone.

Each test runs DuckDB's sqllogictest runner over its file with sql_test.sh:
`unittest --test-dir <the package's folder in the runfiles> --temp-dir-root
$TEST_TMPDIR --require sqlearn test/sql/<file>`. It fails when the runner
fails, and when it prints "No tests ran" (a file it did not find), so a test
never passes having run nothing. The runner is built in the release flavour
whatever the command names (engine/bazel/release.bzl): one program, and
DuckDB under it compiled once.

- `sq_sql_tests(name, runner, srcs, data)`: for each file of `srcs`, the
  test `sql_<its name without its ending>`; the test_suite `name` of them;
  `<name>_runner`, the runner built in release, and
  `<name>_runner_folder_test`, that it is the release's own folder's.
"""

load("@rules_shell//shell:sh_test.bzl", "sh_test")
load(":release.bzl", "sq_in_release")
load(":release_test.bzl", "sq_release_folder_test")

def _stem(src):
    """Return a file's name without its folder and its ending."""
    return src.rpartition("/")[2].rpartition(".")[0]

def sq_sql_tests(name, runner, srcs, data = []):
    """One test a SQL test file, and the suite `name` of them.

    Args:
        name: The test_suite's name.
        runner: DuckDB's unittest program with the extension linked in
            (//engine/sqllogic:unittest).
        srcs: The SQL test files, under the package's test/sql/, as the
            runner takes them (.test, .test_slow, .test_coverage).
        data: What a test may read at run time beside its own file: every
            file under the package's test/. The other tests' files are
            left out of each test's inputs, so an edit to one reruns that
            test alone; any other file reruns them all.
    """
    folder = native.package_name()
    if not srcs:
        fail("No SQL test in {}/test/sql.\nFix: add a sqllogictest file there, as sqlearn_version.test".format(folder))
    tests = {}
    for src in srcs:
        test = "sql_" + _stem(src)
        if test in tests:
            fail("sq_sql_tests(name = \"{}\"): {} and {} would both be the test {}.\nFix: give each SQL test file a name of its own".format(
                name,
                tests[test],
                src,
                test,
            ))
        tests[test] = src

    sq_in_release(
        name = name + "_runner",
        srcs = [runner],
        tags = ["manual"],
        testonly = True,
        visibility = ["//visibility:private"],
    )
    sq_release_folder_test(
        name = name + "_runner_folder_test",
        target_under_test = ":" + name + "_runner",
    )

    others = {src: True for src in srcs}
    for test, src in tests.items():
        sh_test(
            name = test,
            srcs = [Label(":sql_test.sh")],
            args = [
                "$(rootpath :{}_runner)".format(name),
                folder,
                src,
            ],
            data = [":" + name + "_runner", src] + [
                file
                for file in data
                if file not in others
            ],
            size = "small",
            timeout = "moderate",
        )
    native.test_suite(
        name = name,
        tests = [":" + test for test in tests],
    )
