"""What ``just stores`` says: the Mac's stores, their sizes, ages and cleaners."""

import datetime
import os
from pathlib import Path

from validation import _stores

REPO = Path(__file__).resolve().parents[2]


def _page_names() -> list[str]:
    """Return the first column of the page's Mac table, backticks removed."""
    lines = (REPO / "docs/architecture/stores.md").read_text().splitlines()
    start = lines.index("## The Mac")
    names: list[str] = []
    for line in lines[start:]:
        if not line.startswith("|"):
            if names:
                break
            continue
        cell = line.split("|")[1].strip().replace("`", "")
        if cell not in ("Store", "---"):
            names.append(cell)
    return names


def test_every_store_of_the_page_is_listed(tmp_path: Path) -> None:
    """The names ``stores`` lists are the page's Mac rows, in order."""
    assert [s.name for s in _stores.stores(tmp_path)] == _page_names()


def test_a_missing_store_has_size_zero(tmp_path: Path) -> None:
    """A store that is not there takes no bytes."""
    assert _stores.size(tmp_path / "absent") == 0


def test_a_size_does_not_follow_a_symlink_out_of_the_store(tmp_path: Path) -> None:
    """A link to a big folder outside counts as a link, not as the folder."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"x" * 100_000)
    store = tmp_path / "store"
    store.mkdir()
    (store / "small").write_bytes(b"y" * 10)
    os.symlink(outside, store / "link")
    assert _stores.size(store) < 50_000


def test_the_report_names_each_store_its_size_and_its_cleaner(
    tmp_path: Path,
) -> None:
    """Each line carries a name and a cleaner; a missing store reads absent."""
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "f").write_bytes(b"z" * 8192)
    today = datetime.date.fromtimestamp((tmp_path / "build").stat().st_mtime)
    report = _stores.report(tmp_path, today)
    lines = report.splitlines()
    assert len(lines) == len(_stores.stores(tmp_path))
    build = next(line for line in lines if line.startswith("build/"))
    assert "0 days" in build
    assert "absent" in next(line for line in lines if line.startswith("engine/build/"))
    for store in _stores.stores(tmp_path):
        assert store.cleaned_by in report
