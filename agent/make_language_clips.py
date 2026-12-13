"""Speak the landing page's language line once in each language, into web/public/voices/.

The page says "Meera can talk in 11 languages" and lets a visitor press a speaker
to hear it. Rather than call Sarvam on every page view, the eleven clips are made
once, here, with the same voice table the live agent uses (agent/voices.py), so
the voice a visitor hears on the page is the voice that answers the call.

Run it from agent/ with SARVAM_API_KEY set, after editing a `say` line in
web/lib/languages.json:

    python make_language_clips.py            # all eleven
    python make_language_clips.py ta pa      # only these

Costs one short TTS request per language. The clips are committed, so a deploy
does not need the key.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

from voices import voice_for

ROOT = Path(__file__).resolve().parent.parent
LINES = ROOT / "web" / "lib" / "languages.json"
OUT = ROOT / "web" / "public" / "voices"

URL = "https://api.sarvam.ai/text-to-speech"
SAMPLE_RATE = 24000  # what the live agent asks for
PACE = float(os.getenv("TTS_PACE", "1.0"))


def speak(text: str, code: str, api_key: str) -> bytes:
    """One line of text in one language, as mp3 bytes, in that language's Meera voice."""
    model, speaker, language = voice_for(code)
    payload: dict[str, object] = {
        "text": text,
        "target_language_code": language,
        "speaker": speaker,
        "model": model,
        "speech_sample_rate": SAMPLE_RATE,
        "output_audio_codec": "mp3",
        "pace": PACE,
    }
    if model == "bulbul:v4-flash":
        payload["enable_preprocessing"] = True  # reads "11" as a word, not two digits

    response = requests.post(
        URL,
        json=payload,
        headers={"api-subscription-key": api_key, "Content-Type": "application/json"},
        timeout=60,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Sarvam TTS {response.status_code}: {response.text[:200]}")

    audios = response.json().get("audios") or []
    if not audios:
        raise RuntimeError("Sarvam TTS returned no audio")
    return base64.b64decode("".join(audios))


def main(wanted: list[str]) -> int:
    # The lines are in eleven scripts; a Windows console defaults to cp1252.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(".env.local")
    api_key = os.getenv("SARVAM_API_KEY")
    if not api_key:
        print("SARVAM_API_KEY is not set (agent/.env.local)", file=sys.stderr)
        return 1

    lines = json.loads(LINES.read_text(encoding="utf-8"))
    if wanted:
        lines = [line for line in lines if line["code"] in wanted]
        missing = set(wanted) - {line["code"] for line in lines}
        if missing:
            print(f"no such language: {', '.join(sorted(missing))}", file=sys.stderr)
            return 1

    OUT.mkdir(parents=True, exist_ok=True)
    failed = []
    for line in lines:
        code, text = line["code"], line["say"]
        try:
            audio = speak(text, code, api_key)
        except Exception as error:  # one language failing should not stop the rest
            print(f"  {code}  FAILED  {error}", file=sys.stderr)
            failed.append(code)
            continue
        path = OUT / f"{code}.mp3"
        path.write_bytes(audio)
        print(f"  {code}  {len(audio) / 1024:5.0f} KB  {text}")

    print(f"\n{len(lines) - len(failed)} of {len(lines)} written to {OUT}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
