"""Make a short title for a journal entry.

Design notes:
- The prompt is copied word for word from Conor's existing iPhone Shortcut,
  so new titles match the style of the ones already in the vault.
- A title must never stop a note from being written. If Groq fails (offline,
  rate-limited, model retired) or replies with junk, we fall back to the first
  few words of the transcript and log a warning.
- Titles become part of the filename, so characters that macOS or Obsidian
  links can't handle are removed here.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Protocol

log = logging.getLogger(__name__)

TITLE_PROMPT = (
    "If this entry opens with or clearly states its own title, use exactly that title. "
    "Otherwise, write a short, evocative 2-5 word title for it. "
    "Reply with only the title, no punctuation, no explanation. Entry: "
)

MAX_TITLE_WORDS = 10
MAX_TITLE_CHARS = 80
FALLBACK_WORDS = 5
EMPTY_TITLE = "Voice Note"

# Not allowed (or troublesome) in macOS filenames and Obsidian [[links]].
_UNSAFE_CHARS = re.compile(r'[/\\:*?"<>|#^\[\]{}`]')
_FILLER_WORDS = {"so", "um", "uh", "erm", "er", "okay", "ok", "right", "well", "like", "yeah", "hi", "hello"}


class Titler(Protocol):
    def title(self, transcript: str) -> str:
        """Return a raw title suggestion. May raise on failure."""
        ...


class GroqTitler:
    def __init__(self, client: Any, model: str):
        self._client = client
        self._model = model

    def title(self, transcript: str) -> str:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[{"role": "user", "content": TITLE_PROMPT + transcript}],
            # Generous, because reasoning models spend tokens thinking before answering.
            max_completion_tokens=1024,
        )
        return response.choices[0].message.content or ""


def make_title(transcript: str, titler: Titler | None) -> str:
    """Best available title: the model's if usable, otherwise the fallback."""
    if titler is not None and transcript.strip():
        try:
            title = clean_title(titler.title(transcript))
            if title:
                return title
            log.warning("Title model returned an unusable title; using fallback")
        except Exception as e:  # any failure here must not block the note
            log.warning("Title generation failed (%s); using fallback", type(e).__name__)
    return fallback_title(transcript)


def clean_title(raw: str) -> str:
    """Make a model reply safe and tidy for use as a filename. Returns "" if nothing usable."""
    lines = [line.strip() for line in raw.strip().splitlines() if line.strip()]
    if not lines:
        return ""
    text = lines[0]
    text = re.sub(r"^\s*title\s*:\s*", "", text, flags=re.IGNORECASE)
    text = text.replace("*", "").replace("_", " ")
    text = _UNSAFE_CHARS.sub(" ", text)
    text = text.strip(" '‘’“”.,;!-")
    words = text.split()[:MAX_TITLE_WORDS]
    text = " ".join(words)
    if len(text) > MAX_TITLE_CHARS:
        text = text[:MAX_TITLE_CHARS].rsplit(" ", 1)[0]
    return text.strip(" .,;!-")


def fallback_title(transcript: str) -> str:
    """First few meaningful words, capitalised, e.g. "So um I went to the park" -> "I Went To The Park"."""
    words = [re.sub(r"[^\w'’-]", "", w) for w in transcript.split()]
    words = [w for w in words if w]
    while words and words[0].lower() in _FILLER_WORDS:
        words.pop(0)
    if not words:
        return EMPTY_TITLE
    return " ".join(w[0].upper() + w[1:] for w in words[:FALLBACK_WORDS])
