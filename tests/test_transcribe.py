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
    assert call["response_format"] == "verbose_json"  # includes the audio length


def test_silent_audio_gives_empty_transcript(audio):
    assert GroqTranscriber(FakeGroq(transcript=None), model="m").transcribe(audio) == ""


def test_recordings_under_two_seconds_count_as_no_speech(audio):
    # Whisper hallucinates words for silence, e.g. "Wild." for an accidental 0.9 s tap.
    assert GroqTranscriber(FakeGroq(transcript="Wild.", duration=0.9), model="m").transcribe(audio) == ""
    assert GroqTranscriber(FakeGroq(transcript="Good day.", duration=2.0), model="m").transcribe(audio) == "Good day."


def test_missing_duration_keeps_the_transcript(audio):
    assert GroqTranscriber(FakeGroq(transcript="Words.", duration=None), model="m").transcribe(audio) == "Words."


def test_api_errors_become_transcription_errors(audio):
    with pytest.raises(TranscriptionError, match="APIConnectionError"):
        GroqTranscriber(FakeGroq(error=connection_error()), model="m").transcribe(audio)


def test_oversized_file_rejected_before_upload(audio, monkeypatch):
    monkeypatch.setattr(transcribe, "MAX_UPLOAD_BYTES", 4)
    client = FakeGroq(transcript="x")
    with pytest.raises(TranscriptionError, match="25 MB"):
        GroqTranscriber(client, model="m").transcribe(audio)
    assert client.calls == []


import groq
import httpx

from journalos.transcribe import GroqKeyError


@pytest.mark.parametrize("error_cls, status", [(groq.AuthenticationError, 401), (groq.PermissionDeniedError, 403)])
def test_rejected_key_raises_key_error(audio, error_cls, status):
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
    error = error_cls("Invalid API Key", response=response, body=None)
    with pytest.raises(GroqKeyError, match="expired or invalid"):
        GroqTranscriber(FakeGroq(error=error), model="m").transcribe(audio)
