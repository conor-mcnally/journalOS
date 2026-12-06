"""Turn an audio file into text.

Design notes:
- Everything else in the app depends only on the Transcriber protocol (one
  method), so replacing Groq with an on-device option later (issue #4) means
  writing one new class, not touching the pipeline.
- The Groq client is passed in rather than created here. Tests pass a fake,
  so they never touch the network or need an API key.
- Error messages never include transcript text, so logs stay content-free.
- Recordings under MIN_SPEECH_SECONDS count as having no speech: Whisper
  invents words for silence (a 0.9 s accidental tap came back as "Wild."),
  so an empty transcript alone can't catch them. Groq's verbose_json reports
  the audio length for free. Its no_speech_prob was always 0 in testing, so
  it isn't used. If the length is missing, we keep the transcript: a stray
  note is better than a lost entry.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import groq

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # Groq free tier file limit
MIN_SPEECH_SECONDS = 2.0  # shorter recordings are treated as accidental taps


class TranscriptionError(Exception):
    """The audio could not be transcribed."""


class GroqKeyError(TranscriptionError):
    """Groq rejected the API key (expired, revoked or mistyped)."""


class FileTooLargeError(TranscriptionError):
    """The audio is over Groq's upload limit; retrying won't help."""


class Transcriber(Protocol):
    def transcribe(self, audio: Path) -> str:
        """Return the transcript, or "" if there's no speech. Raise TranscriptionError on failure."""
        ...


class GroqTranscriber:
    def __init__(self, client: Any, model: str, language: str = "en"):
        self._client = client
        self._model = model
        self._language = language

    def transcribe(self, audio: Path) -> str:
        size = audio.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise FileTooLargeError(
                f"{audio.name} is {size / 1024 / 1024:.1f} MB; Groq accepts up to 25 MB per file"
            )
        try:
            result = self._client.audio.transcriptions.create(
                file=(audio.name, audio.read_bytes()),
                model=self._model,
                language=self._language,
                response_format="verbose_json",
                temperature=0,
            )
        except (groq.AuthenticationError, groq.PermissionDeniedError) as e:
            raise GroqKeyError("Groq API key expired or invalid") from e
        except groq.APIError as e:
            raise TranscriptionError(f"Groq transcription failed: {type(e).__name__}") from e
        duration = getattr(result, "duration", None)
        if isinstance(duration, (int, float)) and duration < MIN_SPEECH_SECONDS:
            return ""
        return (getattr(result, "text", None) or "").strip()
