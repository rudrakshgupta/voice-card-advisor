"""Tests for opening a call in the language picked on the page. No model, no network."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SARVAM_API_KEY", "not-a-real-key")

from agent import chosen_language, open_in  # noqa: E402
from prompts import BANK_NAME  # noqa: E402


def _ctx(metadata) -> SimpleNamespace:
    return SimpleNamespace(job=SimpleNamespace(metadata=metadata))


@pytest.mark.parametrize(
    "metadata, expected",
    [
        (json.dumps({"language": "ta"}), "ta"),
        (json.dumps({"language": "hi"}), "hi"),
        (json.dumps({"language": "en"}), None),  # English keeps the fixed spoken greeting
        (json.dumps({"language": "xx"}), None),  # not one of the eleven: ignored, not trusted
        (json.dumps({"language": "<script>"}), None),
        (json.dumps({"other": "ta"}), None),
        ("not json", None),
        ("", None),
        (None, None),
    ],
)
def test_only_a_known_language_from_the_dispatch_is_used(metadata, expected):
    assert chosen_language(_ctx(metadata)) == expected


def test_the_opening_in_another_language_carries_every_part_of_the_disclosure():
    told = open_in("ta")
    assert "Tamil" in told and "AI assistant" in told
    assert f"independent concept demo for {BANK_NAME}" in told
    assert f"not a {BANK_NAME} service" in told
    assert "sample data" in told
