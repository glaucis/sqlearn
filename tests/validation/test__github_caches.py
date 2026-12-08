"""What ``just clean local caches`` decides: which Actions caches go."""

import json
import re
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from validation import _github_caches as gc
from validation import _places
from validation._github_caches import Cache

REPO = Path(__file__).resolve().parents[2]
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
    created: str = "2026-11-28T00:00:00Z",
) -> Cache:
    """Return a cache with the given fields."""
    return Cache(id, key, ref, size, accessed, created)


def _ids(caches: list[Cache]) -> list[int]:
    """Return the ids of `caches`, sorted."""
    return sorted(c.id for c in caches)


OURS = "sqlearn-linux-x64-proof"
DUCKDB = "duckdb-linux-x64"
LEGACY = [
    f"build-Linux-X64-build-{H1}",
    f"build-Windows-ARM64-windows-engine-{H1}",
    f"build-Windows-X64-windows-engine-{H1}",
    f"build-macOS-ARM64-macos-checks-{H1}",
    f"build-macOS-ARM64-wheels-{H1}",
    f"build-macOS-ARM64-macos-mutate-{H1}",
    f"build-macOS-ARM64-macos-engine-{H1}",
    f"build-Linux-ARM64-linux-{H1}",
    f"build-Linux-X64-linux-{H1}",
]
"""The nine keys of 2026-11-30, of the workflows before."""


def test_the_newest_of_sqlearns_slot_is_kept() -> None:
    """A passed run saves its own, and the one it replaces goes (spec §6.5)."""
    old = _cache(1, f"{OURS}-100-1", created="2026-11-30T10:00:00Z")
    new = _cache(2, f"{OURS}-200-1", created="2026-11-30T12:00:00Z")
    for order in ([old, new], [new, old]):
        assert _ids(gc.plan(order)[0]) == [1]


def test_two_runs_that_ended_out_of_order_keep_the_one_saved_last() -> None:
    """The run started first may end last: what was saved last is the newest,
    which is what GitHub restores, whatever was read since."""
    late = _cache(
        1, f"{OURS}-100-1", created="2026-11-30T12:00:00Z", accessed="2026-11-30T12:00Z"
    )
    early = _cache(
        2, f"{OURS}-200-1", created="2026-11-30T10:00:00Z", accessed="2026-11-30T14:00Z"
    )
    assert _ids(gc.plan([late, early])[0]) == [2]


def test_two_saved_at_once_keep_the_greater_id() -> None:
    """A tie is broken the same way whatever the order listed."""
    a, b = _cache(1, f"{OURS}-100-1"), _cache(2, f"{OURS}-100-2")
    for order in ([a, b], [b, a]):
        assert _ids(gc.plan(order)[0]) == [1]


def test_each_slot_keeps_its_own() -> None:
    """Another place's, or another slot's, is not an older one of it."""
    caches = [
        _cache(1, f"{OURS}-100-1"),
        _cache(2, "sqlearn-linux-x64-site-200-1"),
        _cache(3, "sqlearn-linux-arm64-proof-300-1"),
    ]
    assert gc.plan(caches) == ([], [])


def test_the_last_read_of_a_toolchains_duckdb_is_kept() -> None:
    """A hash goes out of use when a compiler, DuckDB or the settings change;
    going back to it and forth reads each, so the last read is today's."""
    old = _cache(2, f"{DUCKDB}-{H1}", accessed="2026-11-20T00:00:00Z")
    new = _cache(1, f"{DUCKDB}-{H2}", accessed="2026-11-28T00:00:00Z")
    for order in ([old, new], [new, old]):
        assert _ids(gc.plan(order)[0]) == [2]


def test_duckdbs_layer_of_no_place_is_deleted() -> None:
    """No job names it, so nothing reads it: the wheels' container's, once."""
    caches = [
        _cache(1, f"{DUCKDB}-{H1}"),
        _cache(2, f"duckdb-manylinux-x64-{H1}"),
        _cache(3, f"duckdb-manylinux-arm64-{H2}"),
        _cache(4, f"duckdb-macos-x64-{H1}"),
        *(_cache(10 + i, f"duckdb-{p}-{H1}") for i, p in enumerate(_places.PLACES)),
    ]
    caches = [c for c in caches if c.id != 11]
    delete, unowned = gc.plan(caches)
    assert _ids(delete) == [2, 3, 4]
    assert unowned == []


def test_the_old_caches_stay_until_new_ones_stand() -> None:
    """The old goes only once a newer good one is saved (spec §6.5, §10)."""
    caches = [_cache(i, key) for i, key in enumerate(LEGACY)]
    assert gc.plan(caches) == ([], [])


def test_duckdbs_layer_alone_frees_no_old_cache() -> None:
    """It is half of what the old one held."""
    caches = [_cache(1, LEGACY[-1]), _cache(2, f"{DUCKDB}-{H1}")]
    assert gc.plan(caches) == ([], [])


def test_the_old_caches_of_a_place_go_once_it_has_a_new_one() -> None:
    """That place's, and no other's."""
    caches = [_cache(i, key) for i, key in enumerate(LEGACY)]
    caches.append(_cache(99, f"{OURS}-100-1"))
    delete, unowned = gc.plan(caches)
    assert _ids(delete) == [0, 8]
    assert unowned == []


def test_another_refs_new_cache_frees_no_old_one() -> None:
    """Only main's caches are read by every run."""
    caches = [
        _cache(1, LEGACY[-1]),
        _cache(2, f"{OURS}-100-1", ref="refs/heads/actions-redesign"),
    ]
    assert _ids(gc.plan(caches)[0]) == [2]


@pytest.mark.parametrize("slot", ["linux-x64-slow", "macos-arm64-checks"])
def test_the_cache_of_a_machine_that_is_gone_goes(slot: str) -> None:
    """The places' table has no such machine there, and neither wheel nor site
    is its name: no run would ever read it again (#95)."""
    assert _ids(gc.plan([_cache(1, f"sqlearn-{slot}-100-1")])[0]) == [1]


@pytest.mark.parametrize(
    "key",
    [
        "sqlearn-linux-x64-proof",
        "sqlearn-linux-x64-proof-100",
        "sqlearn-mars-proof-100-1",
        "duckdb-linux-x64-abc",
        "build-zzz",
    ],
)
def test_a_key_of_no_known_form_is_left_and_reported(key: str) -> None:
    """Nobody owns it, so nobody deletes it."""
    cache = _cache(1, key)
    assert gc.plan([cache]) == ([], [cache])


def test_the_keys_are_those_the_actions_write() -> None:
    """The cleaning reads what cache-restore and cache-save name."""
    text = (REPO / ".github/actions/cache-restore/action.yml").read_text()
    keys = re.findall(r"^ +key: (.*)$", text, re.MULTILINE)
    assert len(keys) == 2
    values = {
        "${{ steps.hash.outputs.hash }}": H1,
        "${{ inputs.place }}": "macos-arm64",
        "${{ inputs.slot }}": "slow",
        "${{ github.run_id }}": "12345",
        "${{ github.run_attempt }}": "2",
    }
    for key in keys:
        for name, value in values.items():
            key = key.replace(name, value)
        assert "${{" not in key
        assert gc.plan([_cache(1, key)]) == ([], [])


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


def test_the_tools_packages_are_retired() -> None:
    """prepare no longer keeps them: those of 2026-12-02 go, of every place."""
    hashed = "7e5661801bd9fc89050ff54ff606d4752e072edacee2407ebdf4304a3cd49fb0"
    caches = [_cache(i, f"tools-{p}-{hashed}") for i, p in enumerate(_places.PLACES)]
    assert gc.plan(caches) == (caches, [])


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


def test_a_cache_another_cleaning_deleted_first_is_no_failure() -> None:
    """Two runs may clean at once: what is gone is what was asked for."""
    gh = _Gh([_record(1, "codeql-trap-a")], delete_fails=[1])
    lists = iter([[_record(1, "codeql-trap-a")], []])

    def gone(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if args[0] == "api":
            gh.caches = next(lists)
        return gh(args)

    assert gc.run("o/r", gh=gone) == 0


def test_a_deletion_that_fails_where_the_list_fails_too_is_a_failure() -> None:
    """Not known to be gone."""
    gh = _Gh([_record(1, "codeql-trap-a")], delete_fails=[1])
    codes = iter([0, 1])

    def breaks(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if args[0] == "api":
            gh.list_code = next(codes)
        return gh(args)

    assert gc.run("o/r", gh=breaks) == 1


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


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
BRANCH = "refs/heads/bazel-part-4"


def _bazel(
    id: int,
    place: str = "linux-x64",
    *,
    ref: str = BRANCH,
    created: str = "2026-12-04T10:00:00Z",
    accessed: str = "2026-12-04T10:00:00Z",
) -> Cache:
    """Return one of bazel.yml's entries, saved by run `id`."""
    return _cache(
        id, f"bazel-{place}-{id}-1", ref=ref, created=created, accessed=accessed
    )


def test_the_newest_bazel_entry_of_a_place_and_ref_stays() -> None:
    """A run restores the newest of its place by the prefix, on any ref: a
    branch keeps it too, since part 4 is proven on one."""
    old = _bazel(1, created="2026-12-04T09:00:00Z")
    new = _bazel(2, created="2026-12-04T11:00:00Z")
    for order in ([old, new], [new, old]):
        assert gc.plan(order, now=NOW) == ([old], [])
    on_main = [
        _bazel(3, ref=gc.MAIN),
        _bazel(4, ref=gc.MAIN, created="2026-12-04T11:00Z"),
    ]
    assert _ids(gc.plan(on_main, now=NOW)[0]) == [3]


def test_older_bazel_entries_go() -> None:
    """All but the newest of each place on each ref, read lately or not."""
    caches = [
        _bazel(1, created="2026-12-04T08:00:00Z", accessed="2026-12-04T11:59:00Z"),
        _bazel(2, created="2026-12-04T09:00:00Z"),
        _bazel(3, created="2026-12-04T10:00:00Z"),
        _bazel(4, "linux-arm64", created="2026-12-04T08:00:00Z"),
        _bazel(5, ref="refs/heads/other", created="2026-12-04T08:00:00Z"),
    ]
    delete, unowned = gc.plan(caches, now=NOW)
    assert _ids(delete) == [1, 2]
    assert unowned == []


@pytest.mark.parametrize("place", ["windows-arm64", "windows-x64"])
def test_a_windows_bazel_entry_is_cleaned_by_bazels_rule(place: str) -> None:
    """bazel.yml saves Windows' entries as Linux's (part 8): the newest of
    the place on its ref stays, an older one goes, and a key of a Windows
    processor the table does not have is no Bazel entry at all."""
    old = _bazel(1, place, created="2026-12-04T09:00:00Z")
    new = _bazel(2, place, created="2026-12-04T11:00:00Z")
    linux = _bazel(3, created="2026-12-04T08:00:00Z")
    for order in ([old, new, linux], [linux, new, old]):
        assert gc.plan(order, now=NOW) == ([old], [])
    unknown = _cache(4, "bazel-windows-x86-4-1")
    assert gc.plan([unknown], now=NOW) == ([], [unknown])


def test_a_macos_bazel_entry_is_cleaned_by_bazels_rule() -> None:
    """bazel.yml saves macOS's entries as Linux's (part 7b's task 11): the
    newest of the place on its ref stays, an older one goes, one unread for
    7 days goes, and an Intel Mac's goes, a place the table does not have
    (no Intel Macs, ADR 0062)."""
    old = _bazel(1, "macos-arm64", created="2026-12-04T09:00:00Z")
    new = _bazel(2, "macos-arm64", created="2026-12-04T11:00:00Z")
    linux = _bazel(3, created="2026-12-04T08:00:00Z")
    for order in ([old, new, linux], [linux, new, old]):
        assert gc.plan(order, now=NOW) == ([old], [])
    unread = _bazel(4, "macos-arm64", ref=gc.MAIN, accessed="2026-11-27T12:00:00Z")
    assert gc.plan([unread], now=NOW) == ([unread], [])
    intel = _bazel(5, "macos-x64")
    assert gc.plan([intel], now=NOW) == ([intel], [])


def test_a_bazel_entry_of_an_unknown_place_goes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A place the table no longer has: no run would restore it."""
    places = {k: v for k, v in _places.PLACES.items() if k != "linux-arm64"}
    monkeypatch.setattr(_places, "PLACES", places)
    caches = [_bazel(1), _bazel(2, "linux-arm64")]
    assert _ids(gc.plan(caches, now=NOW)[0]) == [2]


def test_a_bazel_entry_unread_for_a_week_goes() -> None:
    """Wherever it is, so a merged branch's entry does not stay for good.
    ASSUMPTION: read exactly 7 days before is unread for 7 days."""
    week = "2026-11-27T12:00:00Z"
    just_within = "2026-11-27T12:00:01Z"
    for ref in (BRANCH, gc.MAIN):
        assert _ids(gc.plan([_bazel(1, ref=ref, accessed=week)], now=NOW)[0]) == [1]
        kept = _bazel(2, ref=ref, accessed=just_within)
        assert gc.plan([kept], now=NOW) == ([], [])


def test_a_bazel_entry_of_no_known_form_is_left_and_reported() -> None:
    """On main, as any key nobody owns."""
    cache = _cache(1, "bazel-linux-x64-12")
    assert gc.plan([cache], now=NOW) == ([], [cache])


def test_the_age_is_the_clocks_when_run() -> None:
    """`run` gives `plan` the time it runs at."""
    gh = _Gh(
        [
            {
                **_record(1, "bazel-linux-x64-7-1", ref=BRANCH),
                "last_accessed_at": "2020-01-01T00:00:00Z",
            }
        ]
    )
    assert gc.run("o/r", gh=gh) == 0
    assert gh.deleted() == [1]
