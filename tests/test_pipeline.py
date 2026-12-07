import json
from datetime import datetime, timedelta, timezone

import pytest

from journalos.config import parse_config
from journalos.inbox import ReadinessTracker, scan
from journalos.pipeline import Pipeline, Status, process_inbox
from journalos.transcribe import FileTooLargeError, TranscriptionError

STEM = "2026-01-02T18-08-30"
SIDECAR = {"timestamp": "2026-01-02T18:08:30+00:00", "lat": 10.5, "lon": -20.25, "place": "Test Town", "mood": "calm"}


class FakeTranscriber:
    """Returns/raises each value in turn, repeating the last one."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def transcribe(self, audio):
        outcome = self.outcomes[min(self.calls, len(self.outcomes) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeTitler:
    def __init__(self, title="Test Title"):
        self.value = title

    def title(self, transcript):
        return self.value


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 3, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def dirs(tmp_path):
    for name in ("inbox", "vault", "archive"):
        (tmp_path / name).mkdir()
    config = parse_config({
        "INBOX_PATH": str(tmp_path / "inbox"),
        "VAULT_PATH": str(tmp_path / "vault"),
        "ARCHIVE_PATH": str(tmp_path / "archive"),
        "GROQ_API_KEY": "test-key",
    })
    return tmp_path, config


def drop(inbox, sidecar=SIDECAR, stem=STEM):
    (inbox / f"{stem}.m4a").write_bytes(b"fake audio")
    (inbox / f"{stem}.json").write_text(sidecar if isinstance(sidecar, str) else json.dumps(sidecar))
    return scan(inbox)[0]


def pipeline(config, transcriber, clock=None, titler=None):
    return Pipeline(config, transcriber, titler or FakeTitler(), source="groq-test", clock=clock or Clock())


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_happy_path_writes_note_then_archives(dirs):
    root, config = dirs
    item = drop(root / "inbox")
    result = pipeline(config, FakeTranscriber("Synthetic words.")).process(item)

    assert result.status == Status.DONE
    assert result.note == root / "vault" / "Journal" / "2026-01-02 18-08 Test Title.md"
    note = result.note.read_text(encoding="utf-8")
    assert 'location: "Test Town"' in note and 'mood: "calm"' in note
    assert note.endswith("Synthetic words.\n")
    assert files(root / "archive") == [f"2026-01-02/{STEM}.json", f"2026-01-02/{STEM}.m4a"]
    assert files(root / "inbox") == []


def test_existing_note_skips_groq_and_just_archives(dirs):
    root, config = dirs
    item = drop(root / "inbox")
    pipeline(config, FakeTranscriber("Words.")).process(item)
    item = drop(root / "inbox")  # same recording reappears, e.g. crash before archiving
    transcriber = FakeTranscriber("Words.")
    result = pipeline(config, transcriber, titler=FakeTitler("Other Title")).process(item)

    assert result.status == Status.ALREADY_DONE
    assert transcriber.calls == 0
    assert files(root / "vault") == ["Journal/2026-01-02 18-08 Test Title.md"]
    assert files(root / "inbox") == []


@pytest.mark.parametrize(
    "sidecar, outcome, reason",
    [
        ("not json", "Words.", "cannot read JSON"),
        (SIDECAR, FileTooLargeError("too big"), "too big"),
    ],
)
def test_permanent_errors_fail_immediately(dirs, sidecar, outcome, reason):
    root, config = dirs
    item = drop(root / "inbox", sidecar=sidecar)
    result = pipeline(config, FakeTranscriber(outcome)).process(item)
    assert result.status == Status.FAILED
    assert reason in result.reason
    assert files(root / "archive") == [f"failed/{STEM}.json", f"failed/{STEM}.m4a"]
    assert files(root / "vault") == []


def test_no_speech_is_archived_quietly_without_a_note(dirs, caplog):
    caplog.set_level("INFO")
    root, config = dirs
    result = pipeline(config, FakeTranscriber("   ")).process(drop(root / "inbox"))
    assert result.status == Status.SKIPPED and result.note is None
    assert files(root / "vault") == []
    assert files(root / "inbox") == []
    assert files(root / "archive") == [f"2026-01-02/{STEM}.json", f"2026-01-02/{STEM}.m4a"]
    assert "skipped: no speech" in caplog.text
    assert "ERROR" not in caplog.text


def test_name_clash_with_a_different_note_fails_without_touching_it(dirs):
    root, config = dirs
    journal = root / "vault" / "Journal"
    journal.mkdir()
    (journal / "2026-01-02 18-08 Test Title.md").write_text("hand written", encoding="utf-8")
    result = pipeline(config, FakeTranscriber("Words.")).process(drop(root / "inbox"))
    assert result.status == Status.FAILED
    assert (journal / "2026-01-02 18-08 Test Title.md").read_text(encoding="utf-8") == "hand written"


def test_temporary_errors_retry_with_backoff_then_fail(dirs):
    root, config = dirs
    clock = Clock()
    transcriber = FakeTranscriber(TranscriptionError("Groq down"))
    p = pipeline(config, transcriber, clock=clock)
    item = drop(root / "inbox")

    assert p.process(item).status == Status.RETRY  # attempt 1
    assert p.process(item).status == Status.WAITING
    clock.now += timedelta(minutes=1)
    assert p.process(item).status == Status.RETRY  # attempt 2
    clock.now += timedelta(minutes=9)
    assert p.process(item).status == Status.WAITING
    clock.now += timedelta(minutes=1)
    result = p.process(item)  # attempt 3
    assert result.status == Status.FAILED
    assert "gave up after 3 attempts" in result.reason
    assert transcriber.calls == 3
    assert files(root / "archive") == [f"failed/{STEM}.json", f"failed/{STEM}.m4a"]


def test_recovers_after_a_temporary_error(dirs):
    root, config = dirs
    clock = Clock()
    p = pipeline(config, FakeTranscriber(TranscriptionError("blip"), "Words."), clock=clock)
    item = drop(root / "inbox")
    assert p.process(item).status == Status.RETRY
    clock.now += timedelta(minutes=1)
    assert p.process(item).status == Status.DONE


def test_logs_contain_no_transcript_text(dirs, caplog):
    root, config = dirs
    caplog.set_level("DEBUG")
    pipeline(config, FakeTranscriber("Secret synthetic words.")).process(drop(root / "inbox"))
    assert "Secret" not in caplog.text


def test_process_inbox_waits_for_files_to_settle(dirs):
    root, config = dirs
    drop(root / "inbox")
    tracker, p = ReadinessTracker(), pipeline(config, FakeTranscriber("Words."))
    first = process_inbox(root / "inbox", tracker, p)  # first sighting
    assert [i.stem for i in first.items] == [STEM] and first.results == []
    [result] = process_inbox(root / "inbox", tracker, p).results
    assert result.status == Status.DONE
    assert process_inbox(root / "inbox", tracker, p).items == []


from journalos.transcribe import GroqKeyError


def test_invalid_key_leaves_recording_in_inbox_and_rechecks(dirs):
    root, config = dirs
    clock = Clock()
    transcriber = FakeTranscriber(GroqKeyError("Groq API key expired or invalid"))
    p = pipeline(config, transcriber, clock=clock)
    item = drop(root / "inbox")

    for _ in range(5):  # never counts towards the 3 attempts
        assert p.process(item).status == Status.KEY_INVALID
        assert p.process(item).status == Status.WAITING
        clock.now += timedelta(minutes=10)
    assert files(root / "inbox") == [f"{STEM}.json", f"{STEM}.m4a"]
    assert files(root / "archive") == []

    transcriber.outcomes = ["Words."]  # key replaced
    assert p.process(item).status == Status.DONE


# --- photos -----------------------------------------------------------------

from journalos.pipeline import PHOTO_WAIT

TAKEN = "2026-01-01T15:45:47+00:00"


def drop_with_photos(inbox, present=(1, 2), listed=(1, 2)):
    for n in present:
        (inbox / f"{STEM}-{n}.jpg").write_bytes(f"fake jpeg {n}".encode())
    photos = [{"file": f"{STEM}-{n}.jpg", "taken": TAKEN} for n in listed]
    return drop(inbox, sidecar={**SIDECAR, "photos": photos})


def test_photos_are_copied_linked_above_the_transcript_and_cleared(dirs):
    root, config = dirs
    result = pipeline(config, FakeTranscriber("Synthetic words.")).process(drop_with_photos(root / "inbox"))

    assert result.status == Status.DONE
    assert files(root / "vault") == [
        "Journal/2026-01-02 18-08 Test Title.md",
        "Journal/attachments/2026-01-02 18-08-1.jpg",
        "Journal/attachments/2026-01-02 18-08-2.jpg",
    ]
    assert (root / "vault/Journal/attachments/2026-01-02 18-08-2.jpg").read_bytes() == b"fake jpeg 2"
    body = result.note.read_text(encoding="utf-8").split("---\n", 2)[2]
    links, transcript = body.split("\n\n")
    assert links.count("](<attachments/2026-01-02 18-08-") == 2
    assert "text=2026-01-01%2015%3A45%3A47%20%2B00%3A00" in links
    assert transcript == "Synthetic words.\n"
    assert files(root / "inbox") == []
    assert files(root / "archive") == [f"2026-01-02/{STEM}.json", f"2026-01-02/{STEM}.m4a"]


def test_waits_for_a_listed_photo_then_gives_up_on_it(dirs, caplog):
    root, config = dirs
    clock = Clock()
    transcriber = FakeTranscriber("Words.")
    p = pipeline(config, transcriber, clock=clock)
    item = drop_with_photos(root / "inbox", present=(1,), listed=(1, 2))

    for _ in range(3):  # waiting doesn't use up attempts or call Groq
        assert p.process(item).status == Status.WAITING_FOR_PHOTOS
    assert transcriber.calls == 0
    clock.now += PHOTO_WAIT
    result = p.process(item)
    assert result.status == Status.DONE
    assert files(root / "vault") == [
        "Journal/2026-01-02 18-08 Test Title.md",
        "Journal/attachments/2026-01-02 18-08-1.jpg",
    ]
    assert "1 photo(s) never arrived" in caplog.text


def test_late_photo_is_used_when_it_arrives_in_time(dirs):
    root, config = dirs
    p = pipeline(config, FakeTranscriber("Words."))
    inbox = root / "inbox"
    assert p.process(drop_with_photos(inbox, present=(1,))).status == Status.WAITING_FOR_PHOTOS
    (inbox / f"{STEM}-2.jpg").write_bytes(b"fake jpeg 2")
    assert p.process(scan(inbox)[0]).status == Status.DONE
    assert len(files(root / "vault" / "Journal" / "attachments")) == 2


def test_unlisted_photo_is_archived_not_lost(dirs):
    root, config = dirs
    item = drop_with_photos(root / "inbox", present=(1, 2), listed=(1,))
    assert pipeline(config, FakeTranscriber("Words.")).process(item).status == Status.DONE
    assert files(root / "vault" / "Journal" / "attachments") == ["2026-01-02 18-08-1.jpg"]
    assert files(root / "archive") == [f"2026-01-02/{STEM}-2.jpg", f"2026-01-02/{STEM}.json", f"2026-01-02/{STEM}.m4a"]
    assert files(root / "inbox") == []


def test_no_speech_archives_photos_without_copying_them(dirs):
    root, config = dirs
    result = pipeline(config, FakeTranscriber("  ")).process(drop_with_photos(root / "inbox"))
    assert result.status == Status.SKIPPED
    assert files(root / "vault") == []
    assert f"2026-01-02/{STEM}-1.jpg" in files(root / "archive")


def test_failed_recording_takes_its_photos_to_failed(dirs):
    root, config = dirs
    item = drop_with_photos(root / "inbox")
    result = pipeline(config, FakeTranscriber(FileTooLargeError("too big"))).process(item)
    assert result.status == Status.FAILED
    assert files(root / "archive") == [
        f"failed/{STEM}-1.jpg", f"failed/{STEM}-2.jpg", f"failed/{STEM}.json", f"failed/{STEM}.m4a",
    ]


def test_crash_after_note_written_archives_leftover_photos(dirs):
    root, config = dirs
    inbox = root / "inbox"
    pipeline(config, FakeTranscriber("Words.")).process(drop_with_photos(inbox))
    item = drop_with_photos(inbox)  # same recording and photos reappear
    result = pipeline(config, FakeTranscriber("Words.")).process(item)
    assert result.status == Status.ALREADY_DONE
    assert len(files(root / "vault" / "Journal" / "attachments")) == 2  # no second copies
    assert files(inbox) == []
