"""Turn an audio file into text.

Design notes:
- Everything else in the app depends only on the Transcriber protocol (one
  method), so replacing Groq with an on-device option later (issue #4) means
  writing one new class, not touching the pipeline.
- The Groq client is passed in rather than created here. Tests pass a fake,
  so they never touch the network or need an API key.
- Error messages never include transcript text, so logs stay content-free.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import groq

MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # Groq free tier file limit


class TranscriptionError(Exception):
    """The audio could not be transcribed."""


class GroqKeyError(TranscriptionError):
    """Groq rejected the API key (expired, revoked or mistyped)."""


class FileTooLargeError(TranscriptionError):
    """The audio is over Groq's upload limit; retrying won't help."""


class Transcriber(Protocol):
    def transcribe(self, audio: Path) -> str:
        """Return the transcript (may be empty for silent audio). Raise TranscriptionError on failure."""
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
                response_format="json",
                temperature=0,
            )
        except (groq.AuthenticationError, groq.PermissionDeniedError) as e:
            raise GroqKeyError("Groq API key expired or invalid") from e
        except groq.APIError as e:
            raise TranscriptionError(f"Groq transcription failed: {type(e).__name__}") from e
        return (getattr(result, "text", None) or "").strip()
