"""Build the shared Groq client from config."""

from __future__ import annotations

import groq

from journalos.config import Config


def make_groq_client(config: Config) -> groq.Groq:
    # The SDK retries connection errors and 429/5xx responses itself (2 retries).
    return groq.Groq(api_key=config.groq_api_key, timeout=120, max_retries=2)
