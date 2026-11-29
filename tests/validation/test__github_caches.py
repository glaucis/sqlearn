"""What ``just clean-github-caches`` decides: which Actions caches go."""

import json
import subprocess
from collections.abc import Sequence

import pytest

from validation import _github_caches as gc
from validation._github_caches import Cache

H1 = "a" * 40
H2 = "b" * 40
OLD = "5e00ddbb23e84c29df7e8bf129030a94f7a4a82ad33d981dacd8217110b334fe"
SLOT = "Linux-X64-build"


def _cache(
    id: int,
    key: str,
    *,
    ref: str = gc.MAIN,
    size: int = 1000,
    accessed: str = "2026-11-28T00:00:00Z",
) -> Cache:
    """Return a cache with the given fields."""
    return Cache(id, key, ref, size, accessed)


def _ids(caches: list[Cache]) -> list[int]:
    """Return the ids of `caches`, sorted."""
    return sorted(c.id for c in caches)


def test_an_earlier_hash_of_a_slot_is_deleted() -> None:
    """The hash of the most recently accessed cache is today's."""
    old = _cache(1, f"build-{SLOT}-{H1}", accessed="2026-11-20T00:00:00Z")
    new = _cache(2, f"build-{SLOT}-{H2}", accessed="2026-11-28T00:00:00Z")
    delete, unowned = gc.plan([old, new])
    assert _ids(delete) == [1]
    assert unowned == []
    assert _ids(gc.plan([new, old])[0]) == [1]


def test_today_is_the_latest_accessed_not_the_last_listed_nor_highest_id() -> None:
    """The newer-accessed cache has the lower id and is listed first."""
    new = _cache(1, f"build-{SLOT}-{H2}", accessed="2026-11-28T00:00:00Z")
    old = _cache(2, f"build-{SLOT}-{H1}", accessed="2026-11-20T00:00:00Z")
    for order in ([new, old], [old, new]):
        assert _ids(gc.plan(order)[0]) == [2]


def test_equal_access_times_pick_the_greater_id() -> None:
    """A tie is broken the same way whatever the order listed."""
    a = _cache(1, f"build-{SLOT}-{H1}")
    b = _cache(2, f"build-{SLOT}-{H2}")
    for order in ([a, b], [b, a]):
        assert _ids(gc.plan(order)[0]) == [1]


def test_todays_partial_cache_beside_an_older_full_one_is_kept() -> None:
    """Another hash's full cache goes; today's partial one stays."""
    old = _cache(1, f"build-{SLOT}-{H1}", accessed="2026-11-20T00:00:00Z")
    partial = _cache(2, f"build-{SLOT}-{H2}-partial")
    delete, _ = gc.plan([old, partial])
    assert _ids(delete) == [1]


def test_a_partial_cache_of_another_slot_does_not_pair_with_a_full_one() -> None:
    """A full cache in one slot does not delete another slot's partial."""
    full = _cache(1, f"build-{SLOT}-{H1}")
    partial = _cache(2, f"build-Linux-ARM64-build-{H1}-partial")
    assert gc.plan([full, partial])[0] == []


def test_a_build_key_that_is_not_the_form_is_deleted() -> None:
    """``build-zzz`` is neither the form nor an owned one."""
    delete, unowned = gc.plan([_cache(1, "build-zzz")])
    assert _ids(delete) == [1]
    assert unowned == []


def test_the_partial_cache_goes_once_the_full_one_exists() -> None:
    """Of today's hash, the partial one is deleted beside a full one."""
    full = _cache(1, f"build-{SLOT}-{H1}")
    partial = _cache(2, f"build-{SLOT}-{H1}-partial")
    delete, _ = gc.plan([full, partial])
    assert _ids(delete) == [2]


def test_a_partial_cache_alone_is_kept() -> None:
    """With no full cache of its hash, the partial one stays."""
    delete, unowned = gc.plan([_cache(1, f"build-{SLOT}-{H1}-partial")])
    assert delete == []
    assert unowned == []


def test_a_job_name_with_dashes_is_one_slot() -> None:
    """``macos-checks`` is a job name; its slot keeps the dashes."""
    slot = "macOS-ARM64-macos-checks"
    other = "macOS-ARM64-macos-engine"
    caches = [
        _cache(1, f"build-{slot}-{H1}", accessed="2026-11-20T00:00:00Z"),
        _cache(2, f"build-{slot}-{H2}", accessed="2026-11-28T00:00:00Z"),
        _cache(3, f"build-{other}-{H1}", accessed="2026-11-20T00:00:00Z"),
    ]
    delete, _ = gc.plan(caches)
    assert _ids(delete) == [1]
    match = gc.KEY.match(f"build-{slot}-{H1}")
    assert match is not None
    assert match["slot"] == slot


def test_a_build_cache_of_the_old_key_form_is_deleted() -> None:
    """A 64-hex hash then a 40-hex one is the old form."""
    key = f"build-macOS-ARM64-macos-checks-{OLD}-{H1}"
    delete, unowned = gc.plan([_cache(1, key)])
    assert _ids(delete) == [1]
    assert unowned == []


def test_a_retired_kind_is_deleted() -> None:
    """A key with a retired prefix goes."""
    key = f"codeql-trap-1-2.27.6-cpp-{H1}"
    delete, unowned = gc.plan([_cache(1, key)])
    assert _ids(delete) == [1]
    assert unowned == []


def test_another_refs_cache_is_deleted() -> None:
    """A tag's or branch's cache goes, even of today's hash."""
    mine = _cache(1, f"build-{SLOT}-{H1}")
    theirs = _cache(2, f"build-{SLOT}-{H1}", ref="refs/tags/v1.0.0")
    other = _cache(3, "anything", ref="refs/pull/3/merge")
    delete, unowned = gc.plan([mine, theirs, other])
    assert _ids(delete) == [2, 3]
    assert unowned == []


def test_a_cache_nobody_owns_is_left_and_reported() -> None:
    """An unknown key is never deleted; it is returned."""
    cache = _cache(1, "some-other-tool-123")
    delete, unowned = gc.plan([cache])
    assert delete == []
    assert unowned == [cache]


def test_uvs_caches_are_retired() -> None:
    """The setup action no longer keeps uv's download cache: an old one goes."""
    key = f"setup-uv-2-aarch64-apple-darwin-macos-18-3.12.10-{OLD}"
    cache = _cache(1, key)
    delete, unowned = gc.plan([cache])
    assert delete == [cache]
    assert unowned == []


class _Gh:
    """A stand-in for ``gh``: records its calls, answers from a script."""

    def __init__(
        self,
        caches: list[dict[str, object]] | None = None,
        *,
        list_code: int = 0,
        delete_fails: Sequence[int] = (),
    ) -> None:
        self.caches = caches or []
        self.list_code = list_code
        self.delete_fails = set(delete_fails)
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        if args[0] == "api":
            pages = [
                {"total_count": 2, "actions_caches": self.caches[:1]},
                {"total_count": 2, "actions_caches": self.caches[1:]},
            ]
            out = "".join(json.dumps(p) for p in pages)
            return subprocess.CompletedProcess(args, self.list_code, out, "boom")
        code = 1 if int(args[2]) in self.delete_fails else 0
        return subprocess.CompletedProcess(args, code, "", "refused")

    def deleted(self) -> list[int]:
        """Return the ids `gh cache delete` was asked for."""
        return [int(c[2]) for c in self.calls if c[:2] == ["cache", "delete"]]


def _record(
    id: int, key: str, size: int = 1000, ref: str = gc.MAIN
) -> dict[str, object]:
    """Return a cache as GitHub's API lists it."""
    return {
        "id": id,
        "ref": ref,
        "key": key,
        "size_in_bytes": size,
        "created_at": "2026-11-28T21:41:00Z",
        "last_accessed_at": "2026-11-28T22:19:00Z",
    }


def test_gh_failing_deletes_nothing_and_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failed listing is a failure, not an empty list."""
    gh = _Gh([_record(1, "codeql-trap-x")], list_code=1)
    assert gc.run("o/r", gh=gh) != 0
    assert gh.deleted() == []
    assert "Fix:" in capsys.readouterr().err


def test_gh_returning_no_list_deletes_nothing_and_fails() -> None:
    """Output that is no list of caches is a failure too."""

    def gh(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, "not json", "")

    assert gc.run("o/r", gh=gh) != 0


def test_run_deletes_by_id_and_prints_each_deletion_and_the_storage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each deletion is printed with its size, then the storage left."""
    gh = _Gh(
        [
            _record(1, "codeql-trap-x", size=5 * 10**8),
            _record(2, f"build-{SLOT}-{H1}", size=2 * 10**9),
        ]
    )
    assert gc.run("o/r", gh=gh) == 0
    assert gh.deleted() == [1]
    assert gh.calls[0][:3] == ["api", "--paginate", "repos/o/r/actions/caches"]
    assert gh.calls[1] == ["cache", "delete", "1", "--repo", "o/r"]
    out = capsys.readouterr().out
    assert "codeql-trap-x" in out
    assert "0.5 GB" in out
    assert "2.0 GB" in out


def test_an_unowned_key_is_printed_and_not_deleted(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The finding names the key."""
    gh = _Gh([_record(1, "mystery-key")])
    assert gc.run("o/r", gh=gh) == 0
    assert gh.deleted() == []
    assert "mystery-key" in capsys.readouterr().out


def test_a_failed_deletion_fails_and_the_others_still_happen(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The failure is printed, counts as left, and does not stop the rest."""
    gh = _Gh(
        [
            _record(1, "codeql-trap-a", size=10**9),
            _record(2, "codeql-trap-b", size=10**9),
        ],
        delete_fails=[1],
    )
    assert gc.run("o/r", gh=gh) != 0
    assert gh.deleted() == [1, 2]
    captured = capsys.readouterr()
    assert "codeql-trap-a" in captured.err
    assert "storage left: 1.0 GB of 8 GB" in captured.out.splitlines()


def test_exactly_the_limit_passes_and_one_byte_more_fails() -> None:
    """The limit itself is allowed."""
    limit = gc.LIMIT_GB * 10**9
    assert gc.run("o/r", gh=_Gh([_record(1, f"build-{SLOT}-{H1}", size=limit)])) == 0
    over = _Gh([_record(1, f"build-{SLOT}-{H1}", size=limit + 1)])
    assert gc.run("o/r", gh=over) != 0


def test_storage_above_the_limit_after_cleaning_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The total left over the limit fails, naming it and the fix."""
    gh = _Gh([_record(1, f"build-{SLOT}-{H1}", size=(gc.LIMIT_GB + 1) * 10**9)])
    assert gc.run("o/r", gh=gh) != 0
    err = capsys.readouterr().err
    assert "9.0 GB" in err
    assert "Fix:" in err


@pytest.fixture(autouse=True)
def _never_the_real_gh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would run the real ``gh`` (it deletes caches)."""

    def refuse(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"the real gh would run: {list(args)}")

    monkeypatch.setattr(gc, "_real_gh", refuse)
    monkeypatch.setattr(gc.run, "__kwdefaults__", {"gh": refuse})
    monkeypatch.setattr(gc.cli, "__kwdefaults__", {"gh": refuse})


def test_the_cli_names_the_repository_from_gh() -> None:
    """The repository comes from ``gh repo view``."""
    seen: list[list[str]] = []

    def gh(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        if args[0] == "repo":
            return subprocess.CompletedProcess(args, 0, "o/r\n", "")
        return subprocess.CompletedProcess(
            args, 0, json.dumps({"actions_caches": []}), ""
        )

    assert gc.cli([], gh=gh) == 0
    assert seen[1][2] == "repos/o/r/actions/caches"


def test_the_cli_fails_when_gh_cannot_name_the_repository() -> None:
    """No repository, no listing."""

    def gh(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, "", "no")

    assert gc.cli([], gh=gh) == 1
