"""Play each landing-page clip back through Sarvam's transcriber and print what it heard.

The landing page says "Meera can talk in 11 languages" in whichever of the eleven
a visitor picks, and speaks it with that language's own Meera voice. The clips are
made by `python make_language_clips.py`; this checks they say what was written,
the same round-trip the voices in agent/voices.py were chosen by.

Judgement stays with the reader: it prints the written line and the heard line side
by side rather than asserting they match, because a correct clip comes back with the
numeral read out as a word ("11" heard as ग्यारह, பதினொன்று, పదకొండు) and with
spelling that is right but not identical.

    python evals/check_language_clips.py          # all eleven
    python evals/check_language_clips.py ta te    # only these

Needs SARVAM_API_KEY. One short request per language.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env.local")

from voices import VOICES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
LINES = ROOT / "web" / "lib" / "languages.json"
CLIPS = ROOT / "web" / "public" / "voices"

URL = "https://api.sarvam.ai/speech-to-text"
MODEL = "saarika:v2.5"


def heard(path: Path, language: str, api_key: str) -> str:
    with path.open("rb") as audio:
        response = requests.post(
            URL,
            files={"file": (path.name, audio, "audio/mpeg")},
            data={"model": MODEL, "language_code": language},
            headers={"api-subscription-key": api_key},
            timeout=90,
        )
    if not response.ok:
        return f"HTTP {response.status_code}: {response.text[:160]}"
    return response.json().get("transcript", "").strip() or "(nothing)"


def main(wanted: list[str]) -> int:
    # Eleven scripts; a Windows console defaults to cp1252.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        print("SARVAM_API_KEY is not set (agent/.env.local)", file=sys.stderr)
        return 1

    lines = json.loads(LINES.read_text(encoding="utf-8"))
    if wanted:
        lines = [line for line in lines if line["code"] in wanted]

    missing = 0
    for line in lines:
        code = line["code"]
        clip = CLIPS / f"{code}.mp3"
        if not clip.exists():
            print(f"{code}  no clip at {clip}; run make_language_clips.py {code}\n")
            missing += 1
            continue
        print(f"{code}  wrote: {line['say']}")
        print(f"{code}  heard: {heard(clip, VOICES[code][2], api_key)}\n")

    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
