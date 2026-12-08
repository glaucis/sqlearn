"""The documentation site's pages, for GitHub Pages (//:site).

Run as:

    tools/bin/bazel run //:site -- --out <folder>

(`just build local site` lays the folder out first, then runs it into its
`dev/`.) Sphinx's html builder as //:docs_test's first step runs it (`-W
--keep-going --fresh-env`), on a copy of the files that test copies (docs/,
src/sqlearn and MathJax at docs/_static/mathjax, `:docs_test_tree`) and on
Bazel's module (`--site`), in the same environment (check_main.py's
`docs_environment`), into `<folder>`, a path taken from the folder `bazel
run` was started in. The doctrees stay in a temporary folder, out of the
site; the build fails when it lacks MathJax's script. The doctests are
//:docs_test's (`just build local docs`).
"""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import check_main


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The site's pages (//:site).")
    parser.add_argument("--root", required=True, help="the docs test's copy")
    parser.add_argument("--site", required=True, help="the module's site folder")
    parser.add_argument("--out", required=True, help="where the pages go")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Build the pages into `--out`; return 0 when Sphinx and MathJax passed."""
    arguments = _arguments(argv)
    copy = Path(arguments.root).absolute()
    site = Path(arguments.site).absolute()
    out = Path(os.environ.get("BUILD_WORKING_DIRECTORY", ".")) / arguments.out
    scratch = Path(tempfile.mkdtemp(prefix="sq-site-"))
    # check_main's helpers keep their files in the test's folder: this one.
    os.environ["TEST_TMPDIR"] = str(scratch)
    root, made = check_main.copy_root(copy, scratch)
    try:
        environment = check_main.tools_environment(scratch, root)
        check_main.docs_environment(environment, root, site)
        command = [
            sys.executable,
            *("-m", "sphinx", "-W", "--keep-going", "--fresh-env", "-b", "html"),
            *("-d", str(scratch / "doctrees"), "docs", str(out)),
        ]
        code = subprocess.run(command, cwd=root, env=environment, check=False)
        if code.returncode != 0:
            print(check_main.fix_line("sphinx html", []), file=sys.stderr)  # noqa: T201
            return code.returncode
        why = check_main.mathjax_missing(out)
        if why is not None:
            print(why, file=sys.stderr)  # noqa: T201
            return 1
        print(f"{out}: the site's pages")  # noqa: T201
        return 0
    finally:
        if made is not None:
            check_main.removed(made)
        check_main.removed(scratch)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
