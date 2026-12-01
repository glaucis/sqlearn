"""Tests of the build cache's two stores (``validation._build_cache``)."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from validation import _build_cache

KEY = "5f3bbb2b4eb5496fda9b983a3dfb69f6d8b060"


def put(store, name, text="x"):
    """Put a file into a store, by its path there."""
    path = store / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def stores(tmp_path):
    """sqlearn's store and DuckDB's, both empty."""
    for name in ("ccache", "ccache-duckdb"):
        (tmp_path / name).mkdir()
    return tmp_path / "ccache", tmp_path / "ccache-duckdb"


def test_a_copy_of_a_duckdb_object_is_dropped(stores):
    """Its name is its path without the separators: the two stores are folded
    to different depths."""
    ours, duckdb = stores
    copy = put(ours, f"3/5/{KEY}")
    put(duckdb, f"35/{KEY}")
    assert _build_cache.trim(ours, duckdb) == 1
    assert not copy.exists()


def test_an_object_of_sqlearns_alone_stays(stores):
    """It is in no other store."""
    ours, duckdb = stores
    mine = put(ours, f"4/5/{KEY}")
    put(duckdb, f"35/{KEY}")
    assert _build_cache.trim(ours, duckdb) == 0
    assert mine.exists()


@pytest.mark.parametrize("name", ["CACHEDIR.TAG", "3/CACHEDIR.TAG", "3/stats", "stats"])
def test_what_is_not_an_object_stays(stores, name):
    """ccache's own files, though the other store may have the same names."""
    ours, duckdb = stores
    kept = put(ours, name)
    put(duckdb, name)
    assert _build_cache.trim(ours, duckdb) == 0
    assert kept.exists()


def test_ccaches_scratch_folder_is_never_touched(stores):
    """Another ccache may be writing there."""
    ours, duckdb = stores
    kept = put(ours, f"tmp/{KEY}")
    put(duckdb, f"tm/p{KEY}")
    assert _build_cache.trim(ours, duckdb) == 0
    assert kept.exists()


def test_with_no_duckdb_store_nothing_is_dropped(stores):
    """The first run of all: the copies are the only ones."""
    ours, duckdb = stores
    mine = put(ours, f"3/5/{KEY}")
    duckdb.rmdir()
    assert _build_cache.trim(ours, duckdb) == 0
    assert mine.exists()


def test_a_symbolic_link_is_never_followed(stores, tmp_path):
    """Nothing outside the store is removed."""
    ours, duckdb = stores
    outside = put(tmp_path / "outside", f"5/{KEY}")
    (ours / "3").symlink_to(tmp_path / "outside")
    put(duckdb, f"35/{KEY}")
    assert _build_cache.trim(ours, duckdb) == 0
    assert outside.exists()


@pytest.mark.parametrize(
    ("restored", "fills", "temp", "storage"),
    [
        ("true", "true", "/t", "file:///t/ccache-duckdb read-only=true"),
        ("true", "false", "/t", "file:///t/ccache-duckdb read-only=true"),
        ("", "true", "/t", "file:///t/ccache-duckdb"),
        ("false", "true", "/t", "file:///t/ccache-duckdb"),
        ("", "false", "/t", None),
        ("", "", "/t", None),
        ("true", "", "D:\\a", "file:///D:/a/ccache-duckdb read-only=true"),
    ],
)
def test_duckdbs_store_is_read_filled_or_left_alone(restored, fills, temp, storage):
    """Read-only once it was restored; written by the job that fills it; and
    no store at all for another, which would write what nothing saves."""
    found = _build_cache.environment(temp, restored, fills)
    assert found.get("CCACHE_REMOTE_STORAGE") == storage


def test_ccache_works_in_the_folder_that_is_saved():
    """sqlearn's store, the first of the two."""
    found = _build_cache.environment("/home/r/_temp", "true", "")
    assert found["CCACHE_DIR"] == "/home/r/_temp/ccache"


def test_the_environment_is_written_for_the_steps_after(tmp_path):
    """A line a name, after what is there."""
    out = tmp_path / "github.env"
    out.write_text("before=1\n")
    given = {"GITHUB_ENV": str(out), "RUNNER_TEMP": "/t", "RESTORED": "true"}
    assert _build_cache.cli(["env"], given) == 0
    assert out.read_text().startswith(
        "before=1\nCCACHE_DIR=/t/ccache\n"
        "CCACHE_REMOTE_STORAGE=file:///t/ccache-duckdb read-only=true\n"
    )


@pytest.mark.parametrize(
    ("restored", "left", "said"),
    [
        ("true", False, "1 copies of DuckDB's objects dropped"),
        ("", True, "DuckDB's layer was not restored: nothing dropped"),
        ("false", True, "DuckDB's layer was not restored: nothing dropped"),
    ],
)
def test_only_copies_of_a_restored_layer_are_dropped(
    stores, capsys, restored, left, said
):
    """With none restored they are the only ones, or saved by a step that may
    not succeed: the next run's trim takes them."""
    ours, duckdb = stores
    copy = put(ours, f"3/5/{KEY}")
    put(duckdb, f"35/{KEY}")
    given = {"RUNNER_TEMP": str(ours.parent), "RESTORED": restored}
    assert _build_cache.cli(["trim"], given) == 0
    assert copy.exists() == left
    assert said in capsys.readouterr().out


def test_a_manifest_that_moved_on_stays(stores):
    """A changed header is written into the copy, and the read-only one cannot
    take it: dropping it would cost a preprocessing in every later run."""
    ours, duckdb = stores
    for store, name, kind, text in (
        (ours, f"3/5/{KEY}", 1, b"new"),
        (duckdb, f"35/{KEY}", 1, b"old"),
        (ours, f"4/5/{KEY}", 0, b"mine"),
        (duckdb, f"45/{KEY}", 0, b"theirs"),
        (ours, f"6/5/{KEY}", 1, b"same"),
        (duckdb, f"65/{KEY}", 1, b"same"),
    ):
        put(store, name).write_bytes(b"\xcc\xac\x01" + bytes([kind]) + text)
    assert _build_cache.trim(ours, duckdb) == 2
    assert (ours / f"3/5/{KEY}").exists()
    assert not (ours / f"4/5/{KEY}").exists()
    assert not (ours / f"6/5/{KEY}").exists()


@pytest.mark.skipif(shutil.which("ccache") is None, reason="no ccache here")
def test_a_trimmed_store_still_answers_every_compile(tmp_path):
    """The whole of it with the real ccache: a run fills DuckDB's store, the
    next reads it and trims its copies, and the one after compiles nothing."""
    cc = shutil.which("cc")
    assert cc
    (tmp_path / "duck.c").write_text("int duck(int a) { return a + 1; }\n")
    (tmp_path / "ours.c").write_text("int ours(int a) { return a + 2; }\n")

    def build(
        temp: Path, restored: str, *sources: str, fills: str = ""
    ) -> dict[str, int]:
        env = {
            **os.environ,
            **_build_cache.environment(str(temp), restored, fills),
            "CCACHE_CONFIGPATH": str(tmp_path / "none.conf"),
        }
        for command in (["--zero-stats"], *(["", s] for s in sources)):
            argv = (
                ["ccache", *command]
                if command[0]
                else ["ccache", cc, "-c", command[1], "-o", f"{command[1]}.o"]
            )
            subprocess.run(argv, cwd=tmp_path, env=env, check=True, capture_output=True)
        done = subprocess.run(
            ["ccache", "--print-stats"], env=env, check=True, capture_output=True
        )
        lines = done.stdout.decode().split("\n")
        return {k: int(v) for k, v in (x.split("\t") for x in lines if x)}

    first, second = tmp_path / "first", tmp_path / "second"
    assert build(first, "false", "duck.c", fills="true")["cache_miss"] == 1
    shutil.copytree(first / "ccache-duckdb", second / "ccache-duckdb")
    before = sorted(p.name for p in (second / "ccache-duckdb").rglob("*"))
    assert build(second, "true", "duck.c", "ours.c")["cache_miss"] == 1
    assert _build_cache.trim(second / "ccache", second / "ccache-duckdb") > 0
    stats = build(second, "true", "duck.c", "ours.c")
    assert stats["direct_cache_hit"] == 2
    assert stats["cache_miss"] == 0
    assert stats["remote_storage_hit"] >= 1
    assert sorted(p.name for p in (second / "ccache-duckdb").rglob("*")) == before


@pytest.mark.parametrize(("restored", "end"), [("true", " read-only=true'"), ("", "'")])
def test_the_containers_environment_names_the_hosts_folders(restored, end):
    """cibuildwheel's container sees the runner's disk under /host; the ccache
    is the runner's own, a static build."""
    assert _build_cache.container("/home/r/_temp", restored) == (
        'PATH="/host/home/r/_temp/ccache-bin:$PATH" '
        "CCACHE_DIR='/host/home/r/_temp/ccache' "
        "CCACHE_REMOTE_STORAGE='file:///host/home/r/_temp/ccache-duckdb" + end
    )


def test_the_container_is_told_by_cibuildwheels_variable(tmp_path):
    """And the folders are there for it, the runner's."""
    out = tmp_path / "github.env"
    given = {"GITHUB_ENV": str(out), "RUNNER_TEMP": str(tmp_path), "RESTORED": ""}
    assert _build_cache.cli(["container"], given) == 0
    said = _build_cache.container(str(tmp_path), "")
    assert out.read_text() == f"CIBW_ENVIRONMENT_LINUX={said}\n"
    assert (tmp_path / "ccache").is_dir()
    assert (tmp_path / "ccache-duckdb").is_dir()


@pytest.mark.skipif(shutil.which("ccache") is None, reason="no ccache here")
def test_a_job_that_finds_no_layer_and_fills_none_keeps_what_it_compiled(tmp_path):
    """The site's first run: what it saves must not be empty."""
    cc = shutil.which("cc")
    assert cc
    (tmp_path / "duck.c").write_text("int duck(int a) { return a + 1; }\n")
    out = tmp_path / "github.env"
    given = {"GITHUB_ENV": str(out), "RUNNER_TEMP": str(tmp_path), "RESTORED": ""}
    _build_cache.cli(["env"], {**given, "FILLS": "false"})
    told = dict(x.split("=", 1) for x in out.read_text().splitlines())
    env = {**os.environ, **told, "CCACHE_CONFIGPATH": str(tmp_path / "none.conf")}
    subprocess.run(
        ["ccache", cc, "-c", "duck.c", "-o", "duck.o"],
        cwd=tmp_path,
        env=env,
        check=True,
    )
    _build_cache.cli(["trim"], given)
    subprocess.run(["ccache", "--zero-stats"], env=env, check=True)
    subprocess.run(
        ["ccache", cc, "-c", "duck.c", "-o", "duck.o"],
        cwd=tmp_path,
        env=env,
        check=True,
    )
    done = subprocess.run(
        ["ccache", "--print-stats"], env=env, check=True, capture_output=True
    )
    assert b"direct_cache_hit\t1" in done.stdout


@pytest.mark.skipif(shutil.which("ccache") is None, reason="no ccache here")
def test_what_a_run_did_not_use_is_not_kept(tmp_path):
    """The wheels compile some files under a path of their own each time, which
    never hit: without this each run would add them to the layer, for good."""
    cc = shutil.which("cc")
    assert cc
    env = {
        **os.environ,
        "CCACHE_DIR": str(tmp_path / "ccache"),
        "CCACHE_CONFIGPATH": str(tmp_path / "none.conf"),
    }
    env.pop("CCACHE_REMOTE_STORAGE", None)

    def misses(name: str) -> int:
        subprocess.run(["ccache", "--zero-stats"], env=env, check=True)
        argv = ["ccache", cc, "-c", name, "-o", f"{name}.o"]
        subprocess.run(argv, cwd=tmp_path, env=env, check=True)
        done = subprocess.run(
            ["ccache", "--print-stats"], env=env, check=True, capture_output=True
        )
        lines = done.stdout.decode().split("\n")
        return int(dict(x.split("\t") for x in lines if x)["cache_miss"])

    for name in ("used.c", "unused.c"):
        (tmp_path / name).write_text(f"int {name[:-2]}(void) {{ return 1; }}\n")
        assert misses(name) == 1
    # What a run restores is older than the run.
    start = time.time()
    for path in (tmp_path / "ccache").rglob("*"):
        if path.is_file():
            os.utime(path, (start - 5000, start - 5000))
    assert misses("used.c") == 0
    given = {**env, "SQ_CACHE_START": str(int(start))}
    assert _build_cache.cli(["evict"], given) == 0
    assert misses("used.c") == 0
    assert misses("unused.c") == 1


def test_a_run_notes_when_it_began(tmp_path):
    """What was used since is what the layer keeps."""
    out = tmp_path / "github.env"
    given = {"GITHUB_ENV": str(out), "RUNNER_TEMP": "/t"}
    before = int(time.time())
    _build_cache.cli(["env"], given)
    told = dict(x.split("=", 1) for x in out.read_text().splitlines())
    assert before <= int(told["SQ_CACHE_START"]) <= int(time.time())


def test_a_run_that_noted_no_beginning_drops_nothing(tmp_path, capsys):
    """Not knowing what is old, it keeps everything."""
    assert _build_cache.cli(["evict"], {"PATH": str(tmp_path)}) == 0
    assert "nothing dropped" in capsys.readouterr().out
