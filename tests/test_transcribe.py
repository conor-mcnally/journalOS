import pytest

from journalos import transcribe
from journalos.transcribe import GroqTranscriber, TranscriptionError
from tests.fakes import FakeGroq, connection_error


@pytest.fixture
def audio(tmp_path):
    p = tmp_path / "2026-01-02T03-04-05.m4a"
    p.write_bytes(b"fake audio bytes")
    return p


def test_returns_stripped_transcript_and_sends_expected_request(audio):
    client = FakeGroq(transcript="  Hello there.  ")
    assert GroqTranscriber(client, model="whisper-test").transcribe(audio) == "Hello there."
    [call] = client.calls
    assert call["file"] == (audio.name, b"fake audio bytes")
    assert call["model"] == "whisper-test"
    assert call["language"] == "en"


def test_silent_audio_gives_empty_transcript(audio):
    assert GroqTranscriber(FakeGroq(transcript=None), model="m").transcribe(audio) == ""


def test_api_errors_become_transcription_errors(audio):
    with pytest.raises(TranscriptionError, match="APIConnectionError"):
        GroqTranscriber(FakeGroq(error=connection_error()), model="m").transcribe(audio)


def test_oversized_file_rejected_before_upload(audio, monkeypatch):
    monkeypatch.setattr(transcribe, "MAX_UPLOAD_BYTES", 4)
    client = FakeGroq(transcript="x")
    with pytest.raises(TranscriptionError, match="25 MB"):
        GroqTranscriber(client, model="m").transcribe(audio)
    assert client.calls == []
