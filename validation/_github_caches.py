"""Which of the repository's GitHub Actions caches to delete.

``plan`` is a pure rule over the list ``gh`` returns; ``run`` lists, deletes
and checks the storage left (``just clean-github-caches``). The rule is in
``docs/specs/archived/actions-and-caches.md`` section 4.2 and the keys' form in 4.3.
This module imports the standard library only: the cleaning job has no
environment.
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

MAIN = "refs/heads/main"
"""The one ref whose caches are kept."""

LIMIT_GB = 8
"""The storage left above this many GB (10**9 bytes) fails the run."""

KEY = re.compile(r"^build-(?P<slot>.+)-(?P<hash>[0-9a-f]{40})(?P<partial>-partial)?$")
"""A build cache's key: a slot (platform and job), a hash, maybe ``-partial``."""

RETIRED: tuple[str, ...] = ("codeql-trap-", "setup-uv-")
"""Key prefixes of kinds no longer created.

``setup-uv-`` is uv's download cache, kept by ``setup-uv`` until the setup
action turned it off (restoring it took about what the downloads take).
"""

_OLD_SLOT = re.compile(r"-[0-9a-f]{64}$")
"""A slot ending in a 64-hex hash is the old key form: ``KEY`` also matches it.

Still reachable: "Re-run jobs" on a run from before the current key form
saves a key of the old form on `MAIN`, which without this guard would be a
slot of its own, never cleaned.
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
    """

    id: int
    key: str
    ref: str
    size: int
    accessed: str


def plan(caches: list[Cache]) -> tuple[list[Cache], list[Cache]]:
    """Choose the caches to delete, and report those nobody owns.

    Parameters
    ----------
    caches : list of Cache
        Every cache of the repository.

    Returns
    -------
    tuple of (list of Cache, list of Cache)
        What to delete, and what no rule owns (left alone). On `MAIN`, in
        each slot the hash of the most recently accessed cache (the greater id on a
        tie) is today's;
        another hash goes, and today's partial cache goes beside a full one.
        A ``build-`` key of the old form, a key with a `RETIRED` prefix and
        every cache of another ref go.
    """
    delete: list[Cache] = []
    unowned: list[Cache] = []
    current: list[tuple[Cache, re.Match[str]]] = []
    for cache in caches:
        match = KEY.match(cache.key)
        if cache.ref != MAIN or cache.key.startswith(RETIRED):
            delete.append(cache)
        elif match and not _OLD_SLOT.search(match["slot"]):
            current.append((cache, match))
        elif cache.key.startswith("build-"):
            delete.append(cache)
        else:
            unowned.append(cache)
    today: dict[str, str] = {}
    newest: dict[str, tuple[str, int]] = {}
    for cache, match in current:
        slot = match["slot"]
        order = (cache.accessed, cache.id)
        if slot not in newest or order > newest[slot]:
            newest[slot] = order
            today[slot] = match["hash"]
    full = {(m["slot"], m["hash"]) for _, m in current if not m["partial"]}
    for cache, match in current:
        slot, digest = match["slot"], match["hash"]
        if digest != today[slot] or (match["partial"] and (slot, digest) in full):
            delete.append(cache)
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
    delete, unowned = plan(caches)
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
