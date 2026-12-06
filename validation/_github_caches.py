"""Which of the repository's GitHub Actions caches to delete.

``plan`` is a pure rule over the list ``gh`` returns; ``run`` lists, deletes
and checks the storage left (``just clean local caches``). The rule is in
``docs/specs/archived/github-actions.md`` section 6.5, and the keys are those the
``cache-restore`` action writes.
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

LIMIT_GB = 8
"""The storage left above this many GB (10**9 bytes) fails the run."""

_PLACE = r"(?P<place>(?:macos|linux|windows)-(?:arm64|x64))"

OURS = re.compile(rf"^sqlearn-{_PLACE}-(?P<slot>[a-z]+)-\d+-\d+$")
"""sqlearn's layer: its place and slot, then the run that saved it."""

DUCKDB = re.compile(
    r"^duckdb-(?P<place>(?:macos|linux|windows|manylinux)-(?:arm64|x64))"
    r"-[0-9a-f]{40}$"
)
"""DuckDB's layer: its place, then the hash of its compiler and of its sources.
``manylinux`` is the container's that the Linux wheels once built in."""

LEGACY = re.compile(
    r"^build-(?P<place>(?:macOS|Linux|Windows)-(?:ARM64|X64))-.+-[0-9a-f]{40}"
    r"(?:-partial)?$"
)
"""A cache of the workflows before: it goes once its place has a new one."""

BAZEL = re.compile(r"^bazel-(?P<place>(?:linux|windows)-(?:arm64|x64))-\d+-\d+$")
"""``bazel.yml``'s one entry a run: Bazel's disk cache, its downloads and
DuckDB's ccache, restored as the newest of its place, on this ref else the
default branch's. Linux's places and Windows' (part 8 of the move to Bazel)."""

UNREAD = timedelta(days=7)
"""A Bazel entry not read for this long goes, wherever it is."""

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
    caches: list[Cache], *, now: datetime | None = None
) -> tuple[list[Cache], list[Cache]]:
    """Choose the caches to delete, and report those nobody owns.

    Parameters
    ----------
    caches : list of Cache
        Every cache of the repository.
    now : datetime, optional
        The time the cleaning runs at, which a Bazel entry's last read is
        set against; the clock's by default.

    Returns
    -------
    tuple of (list of Cache, list of Cache)
        What to delete, and what no rule owns (left alone). On `MAIN`, the
        newest saved of each place and slot of sqlearn's layer stays, and the
        last read of each place's DuckDB; a tie goes to the greater id. A
        cache of the workflows before goes once its place has a layer of
        sqlearn's, so the old goes only when a newer good one stands. The layer
        of a place or a machine the places' table does not have goes. A key
        with a `RETIRED` prefix goes, and every cache of another ref, but
        Bazel's (`BAZEL`): on each ref the newest saved of each place stays, a
        place the table does not have goes, and one not read for `UNREAD`
        goes wherever it is, so a merged branch's does not stay for good.
    """
    now = datetime.now(UTC) if now is None else now
    delete: list[Cache] = []
    unowned: list[Cache] = []
    groups: dict[str, list[Cache]] = {}
    places: set[str] = set()
    legacy: list[tuple[str, Cache]] = []
    for cache in caches:
        ours, duckdb = OURS.match(cache.key), DUCKDB.match(cache.key)
        old, bazel = LEGACY.match(cache.key), BAZEL.match(cache.key)
        if bazel:
            unread = now - datetime.fromisoformat(cache.accessed) >= UNREAD
            if bazel["place"] not in _places.PLACES or unread:
                delete.append(cache)
            else:
                groups.setdefault(f"bazel {bazel['place']} {cache.ref}", []).append(
                    cache
                )
        elif cache.ref != MAIN or cache.key.startswith(RETIRED):
            delete.append(cache)
        elif ours:
            place, slot = ours["place"], ours["slot"]
            machines = _places.PLACES[place].machines if place in _places.PLACES else ()
            if slot not in (*_places.SLOTS, *(m.name for m in machines)):
                delete.append(cache)
                continue
            places.add(place)
            group = f"sqlearn {place} {slot}"
            groups.setdefault(group, []).append(cache)
        elif duckdb and duckdb["place"] not in _places.PLACES:
            # No job names it any more.
            delete.append(cache)
        elif duckdb:
            groups.setdefault(f"duckdb {duckdb['place']}", []).append(cache)
        elif old:
            legacy.append((old["place"].lower(), cache))
        else:
            unowned.append(cache)
    for group, members in groups.items():
        when = "accessed" if group.startswith("duckdb") else "created"
        members.sort(key=lambda c: (getattr(c, when), c.id))
        delete += members[:-1]
    delete += [cache for place, cache in legacy if place in places]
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
        storage left is above `LIMIT_GB`.
    """
    caches = _list(repo, gh)
    if caches is None:
        return 1
    delete, unowned = plan(caches, now=datetime.now(UTC))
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
