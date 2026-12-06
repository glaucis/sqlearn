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

- `sq_sql_tests(name, runner, srcs, data, sanitized_runner)`: for each file
  of `srcs`, the test `sql_<its name without its ending>`; the test_suite
  `name` of them; `<name>_runner`, the runner built in release, and
  `<name>_runner_folder_test`, that it is the release's own folder's;
  none on Windows, where no stage runs a SQL test.
- With `sanitized_runner` (//engine/sqllogic:unittest_sanitized, the runner
  in the sanitized DuckDB's configuration, engine/bazel/sanitize.bzl), each
  file's twin `sql_<…>_sanitized`, the same file under that runner, and the
  canaries of that build, `<name>_sanitized_canary_<canary>` (asan, ubsan,
  lsan, as CMake's sqllogic-sanitize preset adds them,
  engine/sqllogic/CMakeLists.txt, lines 162-168), each run through the
  launcher with that flavour's options (ASAN_OPTIONS=detect_leaks=1) and
  the locked LLVM's symbolizer, so a report names file and line; the
  test_suite `<name>_sanitized` of them. Each is `full` and macOS's alone,
  as `just test local sanitize` is today.
"""

load("@rules_shell//shell:sh_test.bzl", "sh_test")
load(":compile_test.bzl", "SQ_SANITIZED_CANARIES", "sq_launched_test", "sq_sanitized_canary_test")
load(":platforms.bzl", "SQ_NOT_ON_WINDOWS")
load(":release.bzl", "sq_in_release")
load(":release_test.bzl", "sq_release_folder_test")

def _stem(src):
    """Return a file's name without its folder and its ending."""
    return src.rpartition("/")[2].rpartition(".")[0]

# The sanitized twins' tier and place: the full tier, macOS alone, as
# `just test local sanitize` runs on macOS alone today (validation/_places.py).
_SANITIZED = dict(
    tags = ["full"],
    target_compatible_with = ["@platforms//os:macos"],
)

def sq_sql_tests(name, runner, srcs, data = [], sanitized_runner = None):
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
        sanitized_runner: The runner in the sanitized DuckDB's
            configuration (//engine/sqllogic:unittest_sanitized), whose
            twins and canaries are made when it is given.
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
        # No SQL test runs on Windows: no Windows stage runs them, and
        # DuckDB's test runner is not built there (ruling 10 of part 8a).
        target_compatible_with = SQ_NOT_ON_WINDOWS,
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
            target_compatible_with = SQ_NOT_ON_WINDOWS,
        )
    native.test_suite(
        name = name,
        tests = [":" + test for test in tests],
    )
    if not sanitized_runner:
        return

    twins = []
    for test, src in tests.items():
        twin = test + "_sanitized"
        if twin in tests:
            fail("sq_sql_tests(name = \"{}\"): {} would be both a file's test and {}'s sanitized twin.\nFix: rename the file".format(name, twin, src))
        sq_launched_test(
            name = twin,
            run = Label(":sql_test.sh"),
            programs = [sanitized_runner],
            args = [
                "$(rootpath {})".format(sanitized_runner),
                folder,
                src,
            ],
            data = [src] + [file for file in data if file not in others],
            sanitized = True,
            size = "small",
            timeout = "moderate",
            **_SANITIZED
        )
        twins.append(twin)
    for canary in SQ_SANITIZED_CANARIES:
        test = "{}_sanitized_canary_{}".format(name, canary)
        sq_sanitized_canary_test(
            name = test,
            canary = canary,
            size = "small",
            timeout = "moderate",
            **_SANITIZED
        )
        twins.append(test)

    # By name alone (`bazel test //engine/extension:sql_sanitized`): a suite
    # in //engine/... would be a target outside the full tier that builds
    # the sanitized DuckDB.
    native.test_suite(
        name = name + "_sanitized",
        tags = ["manual"],
        tests = [":" + test for test in twins],
    )
