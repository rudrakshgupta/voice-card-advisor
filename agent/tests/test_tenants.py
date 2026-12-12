"""Every bank folder must be usable by the same code: same shape, no surprises.

The bank is chosen once per process (the TENANT environment variable), so each
bank is checked in its own Python process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

AGENT_DIR = Path(__file__).resolve().parents[1]
TENANTS = sorted(p.name for p in (AGENT_DIR / "tenants").iterdir() if p.is_dir())

CHECK = r"""
import json, kb, rules
from prompts import GREETING, build_instructions
from rules import Profile

cards = kb.all_cards()
categories = set(rules.SPEND_CATEGORIES)
for c in cards:
    assert len(c["pitch_points"]) == 2, c["id"]
    assert set(c["fit"]) <= categories, c["id"]
    assert c["fee_note"] and c["rewards"] and c["tagline"], c["id"]
    assert kb.resolve_card(c["name"])["id"] == c["id"], c["id"]
    assert kb.resolve_card(c["id"])["id"] == c["id"], c["id"]
for entry in kb.load_faq():
    assert entry["q"] and entry["a"] and entry["keywords"], entry["id"]

picks = {}
for spend in rules.SPEND_CATEGORIES:
    r = rules.recommend(Profile.from_raw(primary_spend=spend, monthly_income=200000, employment="salaried", age=32))
    assert r["recommended_card"], spend
    assert len(r["why_it_fits"]) == 2 and r["fees"], spend
    picks[spend] = r["recommended_card"]["id"]
student = rules.recommend(Profile.from_raw(employment="student"))["recommended_card"]["id"]
no_fee = rules.recommend(Profile.from_raw(primary_spend="online_shopping", monthly_income=60000, employment="salaried", fee_preference="no_fee"))

prompt = build_instructions()
bank = kb.bank()
assert bank["name"] in prompt and bank["identity_rule"] in prompt
assert "{" not in prompt.split("# ")[1], "unfilled placeholder in prompt"
print(json.dumps({
    "bank": bank["name"], "cards": len(cards), "faq": len(kb.load_faq()), "picks": picks, "student": student,
    "no_fee_card_fee": kb.resolve_card(no_fee["recommended_card"]["id"])["annual_fee"],
    "no_fee_note": "about_the_fee" in no_fee, "prompt_chars": len(prompt), "greeting": GREETING,
    "mentions_other_bank": any(other in prompt for other in ("Sample Bank", "HDFC") if other not in bank["name"]),
}))
"""


def check(tenant: str) -> dict:
    env = {**os.environ, "TENANT": tenant, "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-c", CHECK], cwd=AGENT_DIR, env=env, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("tenant", TENANTS)
def test_bank_folder_works_with_the_shared_code(tenant):
    out = check(tenant)
    assert out["cards"] >= 4 and out["faq"] >= 15
    assert len(set(out["picks"].values())) >= 3  # different spending leads to different cards
    assert not out["mentions_other_bank"]  # one bank's prompt never names another
    assert out["prompt_chars"] < 22000  # the prompt is re-read every turn; keep it bounded


def test_concept_demo_discloses_itself_and_never_poses_as_the_bank():
    out = check("hdfc_concept")
    greeting = out["greeting"].lower()
    assert "concept demo" in greeting and "not an hdfc bank service" in greeting
    assert out["student"] == "hdfc_fd_backed"  # no income proof: the card against a fixed deposit
    assert out["picks"]["travel"] == "hdfc_regalia_gold" and out["picks"]["fuel"] == "hdfc_indianoil"
    # No free card exists in this set, so the cheapest fit is offered and the tool says so.
    assert out["no_fee_card_fee"] == 500 and out["no_fee_note"] is True
