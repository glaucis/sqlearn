"""What is installed under tools/.pixi against what tools/pixi.lock names
(docs/specs/bazel.md, §6.2): the tools' identity (identity.bzl) reads the lock,
but the tools that run are those installed, so it checks that the two are the
same packages, each of the same name, version and build.
"""

_ARCHIVES = [".conda", ".tar.bz2"]

def _locked_package(line):
    """Return `<name>-<version>-<build>` of a `<url> <sha256>` line of _locked()."""
    url = line.split(" ")[0]
    package = url.rpartition("/")[2]
    for extension in _ARCHIVES:
        if package.endswith(extension):
            return package.removesuffix(extension)
    fail("tools/pixi.lock names a package of no known archive: {}.\nFix: lock the tools again as docs/architecture/setup.md says (pixi writes .conda or .tar.bz2), then bash tools/fetch.sh".format(url))

def sq_installed_problems(locked, installed):
    """Return what differs between the packages locked and those installed.

    Args:
        locked: This machine's packages in tools/pixi.lock, each `<url> <sha256>`,
            as identity.bzl's _locked() returns them.
        installed: The names of the files of tools/.pixi/envs/default/conda-meta
            ending `.json`, one a package installed.

    Returns:
        One line a package locked and not installed, then one a package
        installed and not locked, then `Fix: bash tools/fetch.sh`; an empty
        list when the two are the same.
    """
    wanted = {_locked_package(line): True for line in locked}
    have = {name.removesuffix(".json"): True for name in installed}
    problems = []
    for package in sorted(wanted):
        if package not in have:
            problems.append("{} is locked in tools/pixi.lock but not installed in tools/.pixi".format(package))
    for package in sorted(have):
        if package not in wanted:
            problems.append("{} is installed in tools/.pixi but not locked in tools/pixi.lock".format(package))
    if problems:
        problems.append("Fix: bash tools/fetch.sh")
    return problems
