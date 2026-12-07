from datetime import datetime, timedelta, timezone

import pytest

from journalos import photos as photos_module
from journalos.photos import copy_photos

RECORDED = datetime(2026, 1, 2, 18, 8, 30, tzinfo=timezone.utc)
TAKEN = datetime(2026, 1, 1, 15, 45, 47, tzinfo=timezone.utc)


def inbox_photo(tmp_path, n, data):
    path = tmp_path / "inbox" / f"2026-01-02T18-08-30-{n}.jpg"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


def attachments(vault):
    return vault / "Journal" / "attachments"


def test_copies_in_order_with_journal_naming(tmp_path):
    vault = tmp_path / "vault"
    a, b = inbox_photo(tmp_path, 1, b"fake jpeg A"), inbox_photo(tmp_path, 2, b"fake jpeg B")
    copied = copy_photos(vault, RECORDED, [(a, TAKEN), (b, TAKEN + timedelta(seconds=5))])
    assert [c.name for c in copied] == ["2026-01-02 18-08-1.jpg", "2026-01-02 18-08-2.jpg"]
    assert copied[1].taken == TAKEN + timedelta(seconds=5)
    assert (attachments(vault) / "2026-01-02 18-08-1.jpg").read_bytes() == b"fake jpeg A"
    assert (attachments(vault) / "2026-01-02 18-08-2.jpg").read_bytes() == b"fake jpeg B"
    assert a.exists() and b.exists()  # copying never touches the inbox


def test_never_overwrites_a_different_file(tmp_path):
    vault = tmp_path / "vault"
    attachments(vault).mkdir(parents=True)
    (attachments(vault) / "2026-01-02 18-08-1.jpg").write_bytes(b"someone else's photo")
    [copied] = copy_photos(vault, RECORDED, [(inbox_photo(tmp_path, 1, b"fake jpeg A"), TAKEN)])
    assert copied.name == "2026-01-02 18-08-2.jpg"
    assert (attachments(vault) / "2026-01-02 18-08-1.jpg").read_bytes() == b"someone else's photo"


def test_repeating_after_a_crash_reuses_identical_copies(tmp_path):
    vault = tmp_path / "vault"
    photos = [(inbox_photo(tmp_path, 1, b"fake jpeg A"), TAKEN), (inbox_photo(tmp_path, 2, b"fake jpeg B"), TAKEN)]
    first = copy_photos(vault, RECORDED, photos)
    again = copy_photos(vault, RECORDED, photos)
    assert again == first
    assert len(list(attachments(vault).iterdir())) == 2


def test_the_same_photo_twice_gets_two_names(tmp_path):
    path = inbox_photo(tmp_path, 1, b"fake jpeg A")
    copied = copy_photos(tmp_path / "vault", RECORDED, [(path, TAKEN), (path, TAKEN)])
    assert [c.name for c in copied] == ["2026-01-02 18-08-1.jpg", "2026-01-02 18-08-2.jpg"]


def test_bad_copy_is_removed_and_raises(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    path = inbox_photo(tmp_path, 1, b"fake jpeg A")
    real_read = photos_module.Path.read_bytes
    monkeypatch.setattr(photos_module.Path, "read_bytes",
                        lambda self: b"corrupted" if self.parent.name == "attachments" else real_read(self))
    with pytest.raises(OSError, match="did not save correctly"):
        copy_photos(vault, RECORDED, [(path, TAKEN)])
    assert list(attachments(vault).iterdir()) == []
