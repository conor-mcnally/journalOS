from datetime import datetime, timezone

from journalos.archive import archive_item, fail_item
from journalos.inbox import scan

STEM = "2026-01-02T03-04-05"
WHEN = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def make_pair(inbox, stem=STEM):
    inbox.mkdir(exist_ok=True)
    (inbox / f"{stem}.m4a").write_bytes(b"audio")
    (inbox / f"{stem}.json").write_text("{}")
    return scan(inbox)[0]


def test_archive_moves_both_files_into_date_folder(tmp_path):
    item = make_pair(tmp_path / "inbox")
    folder = archive_item(item, tmp_path / "archive", WHEN)
    assert folder == tmp_path / "archive" / "2026-01-02"
    assert sorted(p.name for p in folder.iterdir()) == [f"{STEM}.json", f"{STEM}.m4a"]
    assert list((tmp_path / "inbox").iterdir()) == []


def test_fail_moves_into_failed_folder(tmp_path):
    item = make_pair(tmp_path / "inbox")
    folder = fail_item(item, tmp_path / "archive")
    assert folder == tmp_path / "archive" / "failed"
    assert (folder / f"{STEM}.m4a").read_bytes() == b"audio"


def test_never_overwrites_files_already_in_archive(tmp_path):
    folder = tmp_path / "archive" / "2026-01-02"
    folder.mkdir(parents=True)
    (folder / f"{STEM}.m4a").write_bytes(b"older")
    archive_item(make_pair(tmp_path / "inbox"), tmp_path / "archive", WHEN)
    assert (folder / f"{STEM}.m4a").read_bytes() == b"older"
    assert (folder / f"{STEM}-1.m4a").read_bytes() == b"audio"


def test_missing_file_is_skipped(tmp_path):
    item = make_pair(tmp_path / "inbox")
    item.sidecar.unlink()
    folder = archive_item(item, tmp_path / "archive", WHEN)
    assert [p.name for p in folder.iterdir()] == [f"{STEM}.m4a"]
