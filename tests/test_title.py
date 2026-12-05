import logging

import pytest

from journalos.title import (
    EMPTY_TITLE,
    TITLE_PROMPT,
    GroqTitler,
    clean_title,
    fallback_title,
    make_title,
)
from tests.fakes import FakeGroq, connection_error

TRANSCRIPT = "So um today the cat knocked the donuts off the counter again."


def test_uses_model_title_and_shortcut_prompt():
    client = FakeGroq(title="Cat Donut Chaos")
    assert make_title(TRANSCRIPT, GroqTitler(client, model="title-test")) == "Cat Donut Chaos"
    [call] = client.calls
    assert call["model"] == "title-test"
    assert call["messages"][0]["content"] == TITLE_PROMPT + TRANSCRIPT


def test_falls_back_when_groq_fails(caplog):
    with caplog.at_level(logging.WARNING):
        title = make_title(TRANSCRIPT, GroqTitler(FakeGroq(error=connection_error()), model="m"))
    assert title == "Today The Cat Knocked The"
    assert "APIConnectionError" in caplog.text
    assert "donuts" not in caplog.text  # no journal content in logs


def test_falls_back_when_model_reply_is_unusable():
    assert make_title(TRANSCRIPT, GroqTitler(FakeGroq(title='  "..." '), model="m")) == "Today The Cat Knocked The"


def test_no_titler_uses_fallback():
    assert make_title(TRANSCRIPT, None) == "Today The Cat Knocked The"


def test_empty_transcript_skips_model():
    client = FakeGroq(title="Should Not Be Used")
    assert make_title("   ", GroqTitler(client, model="m")) == EMPTY_TITLE
    assert client.calls == []


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Cat Donut Chaos", "Cat Donut Chaos"),
        ('"Cat Donut Chaos."', "Cat Donut Chaos"),
        ("Title: Late Shift Burger", "Late Shift Burger"),
        ("**Late Shift Burger**", "Late Shift Burger"),
        ("Rainy Stormy Weather\nThis title reflects the weather.", "Rainy Stormy Weather"),
        ("AC/DC: Live? <Belfast> #1", "AC DC Live Belfast 1"),
        ("[[Linked]] ^block | pipe", "Linked block pipe"),
        ("one two three four five six seven eight nine ten eleven twelve", "one two three four five six seven eight nine ten"),
        ("", ""),
        ("   \n  ", ""),
    ],
)
def test_clean_title(raw, expected):
    assert clean_title(raw) == expected


def test_clean_title_caps_length():
    assert len(clean_title("a" * 50 + " " + "b" * 50)) <= 80


@pytest.mark.parametrize(
    "transcript, expected",
    [
        ("so um I went to the park today with the dog", "I Went To The Park"),
        ("Okay, right, well... Belfast was class", "Belfast Was Class"),
        ("don't forget the milk", "Don't Forget The Milk"),
        ("um uh so", EMPTY_TITLE),
        ("", EMPTY_TITLE),
    ],
)
def test_fallback_title(transcript, expected):
    assert fallback_title(transcript) == expected
