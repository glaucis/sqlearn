"""Which of the repository's GitHub Actions caches to delete.

``plan`` is a pure rule over the list ``gh`` returns; ``run`` lists, deletes
and checks the storage left (``just clean local caches``). The rule is in
``docs/specs/archived/github-actions.md`` section 6.5, the kinds of keys
``bazel.yml``'s, and the old workflows' layers, which no workflow writes or
reads since part 7b's task 13 (#106), kinds it deletes.
This module imports the standard library only: the cleaning job has no
environment.
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from validation import _places

MAIN = "refs/heads/main"
"""The one ref whose caches are kept."""

LIMIT_GB = 45
"""The storage left above this many GB (10**9 bytes) fails the run."""

_PLACE = r"(?P<place>(?:macos|linux|windows)-(?:arm64|x64))"

OURS = re.compile(rf"^sqlearn-{_PLACE}-(?P<slot>[a-z]+)-\d+-\d+$")
"""sqlearn's ccache layer of the old workflows: its place and slot, then the
run that saved it."""

DUCKDB = re.compile(
    r"^duckdb-(?P<place>(?:macos|linux|windows|manylinux)-(?:arm64|x64))"
    r"-[0-9a-f]{40}$"
)
"""DuckDB's ccache layer of the old workflows: its place, then the hash of its
compiler and of its sources. ``manylinux`` is the container's that the Linux
wheels once built in."""

LEGACY = re.compile(
    r"^build-(?P<place>(?:macOS|Linux|Windows)-(?:ARM64|X64))-.+-[0-9a-f]{40}"
    r"(?:-partial)?$"
)
"""A cache of the workflows before those."""

BAZEL = re.compile(rf"^bazel-{_PLACE}-\d+-\d+$")
"""``bazel.yml``'s one entry a run: Bazel's disk cache and its downloads
(and DuckDB's ccache before part 5 of the build loop), restored as the newest
of its place, on this ref else the default branch's. Linux's places, Windows'
(part 8 of the move to Bazel) and macOS's (part 7b's task 11)."""

BRANCH_REF = "refs/heads/"
"""The prefix of a branch's ref; the branch's name follows it."""

UNREAD_BRANCH = timedelta(days=30)
"""A Bazel entry of a branch not read for this long goes; `MAIN`'s never goes
for age."""

RETIRED: tuple[str, ...] = ("codeql-trap-", "setup-uv-", "tools-")
"""Key prefixes of kinds no longer created.

``setup-uv-`` is uv's download cache, kept by ``setup-uv`` until the setup
action turned it off (restoring it took about what the downloads take).
``tools-`` is the locked tools' packages, which ``prepare`` kept on 2026-12-02
alone: unpacking them took longer than fetching them (#92).
"""

Gh = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


@dataclass(frozen=True)
class Cache:
    """One GitHub Actions cache.

    Attributes
    ----------
    id : int
        GitHub's id, what ``gh cache delete`` takes.
    key : str
        The cache key.
    ref : str
        The ref that saved it.
    size : int
        Its size in bytes.
    accessed : str
        When it was last read, an ISO 8601 UTC time (compares as text).
    created : str
        When it was saved, in the same form.
    """

    id: int
    key: str
    ref: str
    size: int
    accessed: str
    created: str


def plan(
    caches: list[Cache],
    *,
    now: datetime | None = None,
    branches: set[str] | None = None,
) -> tuple[list[Cache], list[Cache]]:
    """Choose the caches to delete, and report those nobody owns.

    Parameters
    ----------
    caches : list of Cache
        Every cache of the repository.
    now : datetime, optional
        The time the cleaning runs at, which a Bazel entry's last read is
        set against; the clock's by default.
    branches : set of str, optional
        The names of the branches the repository has; None when they could
        not be read, which deletes nothing by the branch rule.

    Returns
    -------
    tuple of (list of Cache, list of Cache)
        What to delete, and what no rule owns (left alone). Bazel's entries
        (`BAZEL`): on each ref the newest saved of each place stays, a place
        the table does not have goes, and one of a branch not read for
        `UNREAD_BRANCH` goes, so a merged branch's does not stay for good,
        and one of a branch `branches` does not name (deleted after its
        merge) goes whatever its age; a ref that is no branch (a pull
        request's) is left to the age rule. `MAIN`'s never goes for age nor
        for the branch rule, only when a newer one replaces it. A key
        with a `RETIRED` prefix goes, and every other cache of another ref.
        The old workflows' layers (`OURS`, `DUCKDB`, `LEGACY`) are kinds it
        deletes: one of a place the table does not have at once, and on
        `MAIN` each once `MAIN` holds a Bazel entry of its place (a
        `bazel-<place>-…` key on `MAIN`). That alone is
        checked: not which run saved the entry, nor whether a workflow on
        `MAIN` still reads the layers.
    """
    now = datetime.now(UTC) if now is None else now
    delete: list[Cache] = []
    unowned: list[Cache] = []
    groups: dict[str, list[Cache]] = {}
    on_main: set[str] = set()
    old: list[tuple[str, Cache]] = []
    for cache in caches:
        bazel = BAZEL.match(cache.key)
        layer = (
            OURS.match(cache.key) or DUCKDB.match(cache.key) or LEGACY.match(cache.key)
        )
        if bazel:
            unread = (
                cache.ref != MAIN
                and now - datetime.fromisoformat(cache.accessed) >= UNREAD_BRANCH
            )
            deleted = (
                branches is not None
                and cache.ref != MAIN
                and cache.ref.startswith(BRANCH_REF)
                and cache.ref.removeprefix(BRANCH_REF) not in branches
            )
            if bazel["place"] not in _places.PLACES or unread or deleted:
                delete.append(cache)
                continue
            if cache.ref == MAIN:
                on_main.add(bazel["place"])
            groups.setdefault(f"{bazel['place']} {cache.ref}", []).append(cache)
        elif cache.ref != MAIN or cache.key.startswith(RETIRED):
            delete.append(cache)
        elif layer and layer["place"].lower() not in _places.PLACES:
            # No job names it any more.
            delete.append(cache)
        elif layer:
            old.append((layer["place"].lower(), cache))
        else:
            unowned.append(cache)
    for members in groups.values():
        members.sort(key=lambda c: (c.created, c.id))
        delete += members[:-1]
    delete += [cache for place, cache in old if place in on_main]
    return delete, unowned


def _real_gh(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    """Run ``gh`` with `args`, capturing its output."""
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=False)


def _documents(text: str) -> list[object]:
    """Parse every JSON document in `text`, one after another."""
    decoder = json.JSONDecoder()
    out: list[object] = []
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        value, i = decoder.raw_decode(text, i)
        out.append(value)
    return out


def _list(repo: str, gh: Gh) -> list[Cache] | None:
    """Return the repository's caches, or None after printing why not."""
    done = gh(["api", "--paginate", f"repos/{repo}/actions/caches"])
    if done.returncode != 0:
        print(  # noqa: T201
            f"gh could not list the caches of {repo}: {done.stderr.strip()}\n"
            "Fix: run `gh auth status`, then rerun; nothing was deleted",
            file=sys.stderr,
            flush=True,
        )
        return None
    try:
        pages = _documents(done.stdout)
        records = [r for page in pages for r in page["actions_caches"]]  # type: ignore[index]
        caches = [
            Cache(
                int(r["id"]),
                str(r["key"]),
                str(r["ref"]),
                int(r["size_in_bytes"]),
                str(r["last_accessed_at"]),
                str(r["created_at"]),
            )
            for r in records
        ]
    except (ValueError, KeyError, TypeError):
        caches = []
        pages = []
    if not pages:
        print(  # noqa: T201
            f"gh returned no list of caches for {repo}\n"
            f"Fix: run `gh api repos/{repo}/actions/caches` and read its "
            "output; nothing was deleted",
            file=sys.stderr,
            flush=True,
        )
        return None
    return caches


def _branches(repo: str, gh: Gh) -> set[str] | None:
    """Return the names of `repo`'s branches, or None after printing why not."""
    done = gh(["api", "--paginate", f"repos/{repo}/branches", "--jq", ".[].name"])
    names = {line.strip() for line in done.stdout.splitlines() if line.strip()}
    if done.returncode != 0 or not names:
        print(  # noqa: T201
            f"gh could not list the branches of {repo}: {done.stderr.strip()}\n"
            "Fix: run `gh auth status`, then rerun; no entry was deleted for "
            "its branch being gone, the other rules ran",
            file=sys.stderr,
            flush=True,
        )
        return None
    return names


def _of_a_branch(caches: list[Cache]) -> bool:
    """Return whether a Bazel entry of `caches` was saved on a branch not `MAIN`."""
    return any(
        BAZEL.match(c.key) and c.ref != MAIN and c.ref.startswith(BRANCH_REF)
        for c in caches
    )


def _gb(size: int) -> str:
    """Return `size` bytes as GB (10**9) with one decimal."""
    return f"{size / 10**9:.1f} GB"


def run(repo: str, *, gh: Gh = _real_gh) -> int:
    """List the caches of `repo`, delete what `plan` says, check the storage.

    Parameters
    ----------
    repo : str
        ``owner/name``.
    gh : callable
        Runs ``gh`` with a list of arguments and returns the completed
        process; the tests replace it.

    Returns
    -------
    int
        0, or 1 when the list could not be read, a deletion failed, or the
        storage left is above `LIMIT_GB`. A branch list that cannot be read
        is said and fails nothing: no entry goes for its branch being gone.
    """
    caches = _list(repo, gh)
    if caches is None:
        return 1
    # The branches are read only when an entry of a branch could go for them.
    branches = _branches(repo, gh) if _of_a_branch(caches) else None
    delete, unowned = plan(caches, now=datetime.now(UTC), branches=branches)
    failed: list[Cache] = []
    for cache in delete:
        done = gh(["cache", "delete", str(cache.id), "--repo", repo])
        if done.returncode == 0:
            print(f"deleted {cache.key} ({cache.ref}, {_gb(cache.size)})", flush=True)  # noqa: T201
        else:
            failed.append(cache)
            print(  # noqa: T201
                f"could not delete {cache.key} (id {cache.id}): {done.stderr.strip()}",
                file=sys.stderr,
                flush=True,
            )
    if failed:
        # Another cleaning may have deleted them first: gone is what was asked.
        there = _list(repo, gh)
        if there is not None:
            ids = {cache.id for cache in there}
            failed = [cache for cache in failed if cache.id in ids]
    for cache in unowned:
        print(f"nobody owns {cache.key} ({_gb(cache.size)}); left", flush=True)  # noqa: T201
    gone = {c.id for c in delete} - {c.id for c in failed}
    left = sum(c.size for c in caches if c.id not in gone)
    print(f"storage left: {_gb(left)} of {LIMIT_GB} GB", flush=True)  # noqa: T201
    code = 1 if failed else 0
    if left > LIMIT_GB * 10**9:
        print(  # noqa: T201
            f"the caches left take {_gb(left)}, above {LIMIT_GB} GB\n"
            "Fix: find the largest kind with `gh cache list --sort "
            "size_in_bytes`, then retire it or add its rule to "
            "validation/_github_caches.py",
            file=sys.stderr,
            flush=True,
        )
        code = 1
    return code


def _repo(gh: Gh) -> str | None:
    """Return this checkout's ``owner/name`` from ``gh repo view``."""
    done = gh(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"])
    name = done.stdout.strip()
    return name if done.returncode == 0 and name else None


def cli(argv: Sequence[str], *, gh: Gh = _real_gh) -> int:
    """Clean the caches of the repository ``gh`` names.

    Parameters
    ----------
    argv : sequence of str
        Nothing.
    gh : callable
        See `run`.

    Returns
    -------
    int
        `run`'s code, 1 when the repository is unknown, or 2 for an argument.
    """
    if argv:
        print("usage: python -m validation._github_caches", file=sys.stderr)  # noqa: T201
        return 2
    repo = _repo(gh)
    if repo is None:
        print(  # noqa: T201
            "gh could not name the repository\n"
            "Fix: run from the checkout with `gh auth status` passing",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return run(repo, gh=gh)


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
