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


from datetime import date

from journalos.archive import prune_archive

TODAY = date(2026, 1, 20)


def dated(archive, name, files=("a.m4a", "a.json")):
    folder = archive / name
    folder.mkdir(parents=True)
    for f in files:
        (folder / f).write_bytes(b"x")
    return folder


def test_prune_deletes_audio_only_from_folders_older_than_retention(tmp_path):
    keep = dated(tmp_path, "2026-01-05")  # exactly 15 days old: untouched
    old = dated(tmp_path, "2026-01-04")  # 16 days old: audio deleted
    assert prune_archive(tmp_path, 15, TODAY) == [old]
    assert sorted(p.name for p in keep.iterdir()) == ["a.json", "a.m4a"]
    assert [p.name for p in old.iterdir()] == ["a.json"]  # sidecar kept forever


def test_prune_reports_nothing_once_audio_is_gone(tmp_path):
    dated(tmp_path, "2026-01-01")
    prune_archive(tmp_path, 15, TODAY)
    assert prune_archive(tmp_path, 15, TODAY) == []


def test_prune_zero_keeps_forever(tmp_path):
    old = dated(tmp_path, "2020-01-01")
    assert prune_archive(tmp_path, 0, TODAY) == []
    assert old.exists()


def test_prune_never_touches_failed_or_non_date_folders(tmp_path):
    failed = dated(tmp_path, "failed")
    other = dated(tmp_path, "my stuff")
    prune_archive(tmp_path, 1, TODAY)
    assert len(list(failed.iterdir())) == 2 and len(list(other.iterdir())) == 2


def test_prune_leaves_unexpected_files(tmp_path):
    folder = dated(tmp_path, "2020-01-01", files=("a.m4a", "keep-me.txt"))
    prune_archive(tmp_path, 15, TODAY)
    assert [p.name for p in folder.iterdir()] == ["keep-me.txt"]


def test_prune_missing_archive_is_fine(tmp_path):
    assert prune_archive(tmp_path / "nope", 15, TODAY) == []


def test_archive_moves_the_photos_it_is_given(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / f"{STEM}-1.jpg").write_bytes(b"fake jpeg")
    (inbox / f"{STEM}-2.jpg").write_bytes(b"fake jpeg")
    item = make_pair(inbox)
    folder = archive_item(item, tmp_path / "archive", WHEN, photos=[item.photos[1]])
    assert sorted(p.name for p in folder.iterdir()) == [f"{STEM}-2.jpg", f"{STEM}.json", f"{STEM}.m4a"]
    assert [p.name for p in inbox.iterdir()] == [f"{STEM}-1.jpg"]


def test_fail_takes_all_photos(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / f"{STEM}-1.jpg").write_bytes(b"fake jpeg")
    folder = fail_item(make_pair(inbox), tmp_path / "archive")
    assert sorted(p.name for p in folder.iterdir()) == [f"{STEM}-1.jpg", f"{STEM}.json", f"{STEM}.m4a"]
    assert list(inbox.iterdir()) == []
