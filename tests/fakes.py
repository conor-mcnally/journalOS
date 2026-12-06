"""A stand-in for groq.Groq with the same shape, so tests never hit the network."""

from types import SimpleNamespace

import groq
import httpx


def connection_error() -> groq.APIConnectionError:
    return groq.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))


class FakeGroq:
    def __init__(self, transcript="", title="", error: Exception | None = None, duration: float | None = 10.0):
        self.transcript = transcript
        self.duration = duration
        self.title = title
        self.error = error
        self.calls: list[dict] = []
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._transcribe))
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._complete))

    def _transcribe(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(text=self.transcript, duration=self.duration)

    def _complete(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.title))])
