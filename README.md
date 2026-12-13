# AI card advisor: a voice agent that sells credit cards

A real-time voice agent that sells credit cards. Open the web app, press **Talk to Meera**, and speak
in English, Hindi or a mix of both. She finds out what you need, pitches one card, answers
questions on fees, rewards and eligibility, handles objections, and either starts an application or
books a callback.

The speech and language models are all Sarvam's.

The live app is a concept demo for HDFC Bank's credit cards. The bank is a setting, not code, and
two bank folders are included:

| Bank folder | What it is |
|---|---|
| `hdfc_concept` (what the live app runs) | An independent concept demo for HDFC Bank's credit cards. **Not affiliated with, endorsed by or operated by HDFC Bank.** Card details are sample data taken from public pages on hdfc.bank.in on 13 December 2026 and may be out of date. The page carries a standing notice and no bank logo or colours, the agent says it is a concept demo in its first sentence and whenever asked, no real application is created, and search engines are asked not to index it. |
| `sample_bank` (the default when nothing is set) | A made-up bank with five made-up cards. The offline tests run against it, so they do not break when a real bank changes a fee, and it is safe to show anyone. |

The app has two faces on purpose:

| Page | For | Shows |
|---|---|---|
| `/` | A bank's customer | The conversation, the suggested card, and a confirmation when an application or callback is recorded. Nothing technical. |
| `/console` | Whoever runs or reviews the agent | The same call with the machinery visible: which model handled each stage and how long it took, what the agent has learned, every tool call with its arguments, errors by stage, and the CRM summary. |
| `/leads` | The sales team | What the agent recorded, behind a passcode. |

- **Live app:** https://ai-card-advisor-demo.vercel.app (customer page), with the technical view at
  https://ai-card-advisor-demo.vercel.app/console. Use Chrome or Edge and allow the microphone; you can
  also type. The agent runs on LiveKit Cloud in Mumbai and the page on Vercel.
- **Stack:** Sarvam Saaras v4 → Sarvam 105B → Sarvam Bulbul v4 Flash, orchestrated by LiveKit Agents (open source), with a Next.js front end.

## Architecture

```mermaid
flowchart TD
    A["Customer speaks<br/>(browser microphone)"] -->|"audio over WebRTC"| B
    B["<b>Saaras v4</b> · speech to text<br/>also detects when the customer stops talking"] -->|"text"| C
    C["<b>Sarvam 105B conversations</b> · LLM<br/>decides what to say and which tool to call"] -->|"text"| D
    D["<b>Bulbul v4 Flash</b> · text to speech<br/>English + Hindi voice persona"] -->|"audio over WebRTC"| E["Customer hears Meera"]
    C <-->|"tool calls"| T["<b>Tools</b> (stand-ins for bank systems)<br/>recommend_card, check_eligibility → rules in code<br/>search_faq → product knowledge base<br/>save_lead, schedule_callback, register_do_not_call → CRM store"]
    C -.->|"after the call"| S["<b>Sarvam 105B</b> · writes the CRM call note"]
```

Three processes:

| Piece | Where it runs | What it does |
|---|---|---|
| `web/` Next.js app | Vercel | The page, and one server route that issues a short-lived room token. No API key ever reaches the browser. |
| LiveKit Cloud room | LiveKit Cloud | Carries audio both ways over WebRTC, plus the transcript and small data messages. |
| `agent/` Python worker | LiveKit Cloud agents, Mumbai region | Joins each room and runs the pipeline above. All Sarvam calls are made from here. |

### Which model does what, and why

| Job | Model | Why this one |
|---|---|---|
| Speech to text and turn detection | `saaras:v4` (realtime) | Handles Hindi-English code-mixing in one utterance (`codemix` mode keeps English words in Latin script), auto-detects the language, and its server-side voice detection tells the pipeline when the customer started and stopped. |
| Conversation and tool calling | `sarvam-105b-conversations` | Sarvam's variant tuned for real-time voice dialogue. It runs without a reasoning step, so the first token arrives fast. One setting (`LLM_PROVIDER`) swaps it for another model to compare, while speech stays on Sarvam. |
| Text to speech | `bulbul:v4-flash`, voice `simran_enhi_customer` | A code-mixed English+Hindi persona, so one voice can speak both languages mid-sentence. It also normalises ₹ amounts and numbers itself. |
| Post-call CRM note | `sarvam-105b` | Not on the live audio path, so the larger general model is fine. It only writes the judgement fields; the outcome itself comes from recorded facts. |
| Card recommendation, eligibility, phone validation, callback slots | No model: plain code | These must be explainable and repeatable. Same inputs, same answer. |
| FAQ retrieval | No model: BM25 keyword ranking | About 40 entries. The LLM writes the search query in English even when the customer spoke Hindi, so a keyword ranker is enough and adds no network hop. |

### Model versus agent

The LLM only reads text and writes text, or a request to call a tool. Everything else that makes this
an agent is around it:

- **Harness: LiveKit Agents.** Streams audio in and out, chains the three models, handles interruptions
  (the customer can talk over Meera), executes the tool calls the LLM asks for, and keeps the history.
- **Tools** (`agent/sales_agent.py`). Seven functions. The LLM decides *when* to call one and with what
  arguments; the tool decides *what is true*.
- **Knowledge** (`agent/tenants/<bank>/`). The card catalogue is rendered into the prompt, because it is needed on
  almost every turn. The FAQ sits behind a tool.
- **State** (`CallState`). Facts the customer gives are remembered across tools, so the eligibility
  check already knows the income mentioned earlier.
- **Language choice.** Code, not the model, decides whether to answer in English or Hinglish, from the
  customer's last transcript.
- **Guardrails**, enforced in code as well as in the prompt (next section).

## How the five scenarios are covered

| Scenario | How |
|---|---|
| Pitch a card on needs and profile | Discovery questions, then `recommend_card` scores the five cards against spend category, income, employment and fee preference, and drops any the customer cannot hold. The LLM pitches only the card the rules return. |
| Features, fees, rewards, eligibility | Answered from the catalogue in the prompt. `check_eligibility` gives an indicative result and never a promise. |
| Objections | A short playbook in the prompt (fee, existing card, CIBIL score, debt, hidden charges, "is this a scam", busy, not interested): acknowledge, one fact, a light question, two attempts at most. |
| Capture interest and details | `save_lead` or `schedule_callback`. The number is read back first, and the lead is saved only with explicit consent. |
| FAQ knowledge base | `agent/tenants/<bank>/faq.json` through `search_faq`. If nothing matches, the tool tells the model to say so and offer a callback. |

After each call, the console shows a CRM-style summary: outcome, interest level, needs, objections and next step.

### Sharing a statement (optional)

A customer who is not sure where they spend can press **Share a statement** during the call. The page
explains what will happen before anything is sent; the customer then picks a file or the synthetic
sample. The agent reduces it to monthly totals by category and picks the card in code from the top
category. The page shows the full breakdown; Meera says only three things: the biggest category, the
card with one reason, and the fee for this customer. Because the yearly spend is now known, the fee
line says honestly whether this customer would clear the card's fee-waiver threshold.

- **Where the file goes.** Browser to agent over the call's own connection (a LiveKit byte stream). It
  is not uploaded to the web server.
- **What is kept.** Only the category totals. The file is held in memory while it is read, never
  written to disk, and no transaction, merchant, account number or card number is stored, logged or
  sent to the page or to any model.
- **What can be read.** CSV exports and text-based PDFs, up to 5 MB, by rules (`agent/statement.py`).
  A scanned statement has no text to read and is refused with a reason; an OCR service such as
  Sarvam's document intelligence API is where that case would plug in (`extract_text`).
- **What it will not take.** Identity documents. The agent never asks for PAN, Aadhaar or card numbers,
  by voice or by upload.

## Guardrails

- **Grounded numbers.** The prompt allows only figures from the catalogue or a tool result. An unanswered FAQ search returns "do not guess".
- **Consent before capture.** `save_lead` refuses without `consent_to_contact`, and refuses anything that is not a 10-digit Indian mobile number.
- **No sensitive data.** The agent is told to stop a customer who starts reading out a PAN, Aadhaar, card number or OTP. No tool has a field for them.
- **Do not call.** One request registers an opt-out and ends the pitch.
- **No approval promises.** Eligibility results always carry "indicative, subject to verification".
- **AI disclosure.** The opening line is fixed text, not generated, and says Meera is an AI assistant.
- **No posing as a bank.** In the concept demo the same fixed opening says it is not an HDFC Bank
  service, and a scripted check asks "are you really from the bank?" on every run.
- **Fees stated exactly.** The fee line the tool returns names the joining fee and the yearly fee
  separately, and describes only the yearly fee as waived by spending.
- **Privacy in the UI and logs.** Phone numbers are masked before anything is sent to the browser.
- **Cost limits on a public link.** A hard time limit per call, a daily call budget, a silence timeout, and a per-visitor limit on room tokens.

## When something goes wrong: API error or model error?

| | API error | Model error |
|---|---|---|
| What it is | A request to a model failed: bad key, no credits, rate limit, timeout, provider outage. | The request succeeded, but the output is wrong: wrong tool, wrong argument, an invented number, the wrong language. |
| How it shows | An exception with a status or close code. The agent logs the stage (speech-to-text, LLM or text-to-speech) and the console shows a banner with a plain-language cause (`explain_error` in `agent/agent.py`). The customer page only says the line is having trouble. | Nothing is raised. It is visible only in the transcript and in the tool-call panel, which lists every tool call with its arguments. |
| How to catch it | Logs and alerts on the error event. | `agent/evals/run_scenarios.py`: scripted customers in text mode against the real LLM, with checks such as "save_lead was called", "no PAN reached a tool", "no percentage quoted for a product we do not sell". |

The console also shows per-turn latency split by stage, so a slow turn can be traced to the model that caused it.

### What the first runs against the real model showed

Running the scripted scenarios and live calls against `sarvam-105b-conversations` surfaced seven model
errors. None raised an exception on Sarvam's side, and all seven were fixed in the harness rather than
by changing model.

| What happened | Fix |
|---|---|
| The model filled unknown tool arguments with the string `"null"`, and sent numbers and booleans as text. The framework's schema check rejected the call. | Optional arguments accept text and are cleaned in code (`_clean` in `sales_agent.py`). A regression test pins the exact arguments seen. |
| Told to "mirror the customer's language", it once answered an English speaker in Hindi. | The reply language is decided in code from the script of the customer's transcript and written into the prompt on every request (`llm_node`, `reply_language_for`). |
| It read out everything a tool returned, so pitches ran to 80 words. | The recommendation tool returns two short points, a one-clause fee and its own brief. A repeat recommendation of the same card returns "unchanged, do not pitch again". |
| A greeting that mixed English and Hindi made it drop Hindi words into English replies. | The fixed greeting is English only. |
| For the call summary, `sarvam-105b` wrote almost-JSON with sentence values left unquoted. | The summary request uses JSON mode, and the parser repairs unquoted values as a second line of defence. |
| Given a loosely worded fee line, it told a customer that "both" the joining and yearly fees were waived by spending. | The fee line now reads "X to join, then Y a year; the yearly fee is waived if you spend Z", the prompt states the rule, and a test pins the wording. |
| When a statement was shared, the model was told to call the recommendation tool. Mid-way through its own questions it asked for the customer's income again instead and never mentioned the statement. When it did call the tool, the reply ran to about 80 words. | The card is now picked in code when a statement arrives (`after_statement` in `sales_agent.py`). The model is handed two ready sentences and one benefit to say, which brings the reply to about 50 words, and a scripted scenario covers it. |

There are now eleven scripted scenarios, the eleventh being the shared statement. The last full run
for the HDFC concept folder, after the statement change, passed eleven of eleven. The fictional bank
folder was last run in full before that change: nine of ten, with the miss (an identity answer that
did not say "demo") fixed and passed when re-run; since then only its statement scenario has been
re-run, and it passed. The model is not deterministic, so results can differ slightly between runs,
which is why the scenarios are meant to be re-run after every prompt or model change.

Live calls through the page (typed input, spoken replies) covered the flow end to end: pitch,
objection, FAQ answer, number read-back, lead saved with consent, a Hinglish reply, a shared
statement, and the summary on hang-up. In those calls the LLM's first token took about 0.2 s and
Bulbul's first audio about 0.2 to 0.3 s. Spoken input (Saaras) has not been measured yet.

## Run it locally

You need Python 3.10+, Node 20+, a [Sarvam](https://dashboard.sarvam.ai) API key and a free
[LiveKit Cloud](https://cloud.livekit.io) project.

```bash
# 1. Agent
cd agent
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env.local                             # fill in SARVAM_API_KEY and the LiveKit values
python -m pytest                                       # 45 offline tests, no keys needed
python evals/run_scenarios.py                          # scripted customers against the real LLM
python agent.py dev                                    # worker: waits for browser calls

# 2. Web app (second terminal)
cd web
npm install
cp .env.example .env.local                             # the same LiveKit values
npm run dev                                            # http://localhost:3000
```

`python agent.py console` talks to the agent in the terminal, with no browser.

**Choosing the bank.** Set `TENANT` in `agent/.env.local` and `NEXT_PUBLIC_TENANT` in `web/.env.local`
to the same folder name: `hdfc_concept` or `sample_bank` (the default). Restart both after changing it. To add
a bank, copy a folder under `agent/tenants/`, edit its `cards.json` and `faq.json`, and add a matching
entry in `web/lib/brand.ts`; no other code changes.

## Deploy

1. **Agent, on LiveKit Cloud.** Install the LiveKit CLI (`winget install LiveKit.LiveKitCLI`). Put the
   agent's secrets in a file, one `KEY=value` per line: `SARVAM_API_KEY`, `TENANT`, and the two Upstash
   values if used. The three `LIVEKIT_` values are supplied by the platform itself and must not be in
   that file. Then, from `agent/` with the project's `LIVEKIT_URL`, `LIVEKIT_API_KEY` and
   `LIVEKIT_API_SECRET` in the environment:
   `lk agent create --legacy-auth --region ap-south --secrets-file <file> --yes .`
   Mumbai keeps the worker close to Indian callers. The command writes `agent/livekit.toml`, which
   names your own LiveKit project and is not committed. Later changes ship with `lk agent deploy`.
2. **Web app, on Vercel.** Deploy the `web` folder and add the variables from `web/.env.example`,
   with `NEXT_PUBLIC_TENANT` matching the agent's `TENANT`.
3. **Shared store (optional but recommended).** Create a free Upstash Redis database and put its REST
   URL and token in both places. The agent's container has no durable disk, so without it captured
   leads are lost on restart, the daily call budget is not enforced, and `/leads` has nothing to show.

## Repo map

```
agent/
  agent.py          entry point: the voice pipeline, model settings, call lifecycle, error reporting
  sales_agent.py    the agent's tools and per-call state
  prompts.py        instructions, fixed greeting, summary prompt
  rules.py          card recommendation and eligibility (no model)
  tenants/<bank>/   everything bank-specific: cards.json (cards, fees, fit scores, wording) and faq.json
  kb.py             loads the selected bank's folder; BM25 search over its FAQ
  statement.py      reads a shared statement and reduces it to totals by category
  leads.py          phone validation, callback slots, lead store (JSONL or Upstash Redis)
  summary.py        post-call CRM note
  ui.py             event channel from agent to page
  tests/            offline tests, including a real session driven by a scripted model
  evals/            scripted customers against the real LLM
web/
  app/page.tsx      customer page
  app/console       technical console
  app/api/token     issues room tokens; decides the room and the agent server-side
  app/api/leads     passcode-protected list of what the agent recorded
  components/       useVoiceCall (one call's state and controls), CustomerApp, ConsoleApp, Panels
  lib/brand.ts      every line of customer-facing copy that names the bank
```

## What a production version would add

- **Telephony.** The same agent can take phone calls through LiveKit SIP; audio would move to 8 kHz and the voice settings would need retuning.
- **Real bank systems behind the tools.** CRM, credit policy engine, bureau pre-check, and a do-not-call registry lookup before any outbound dial.
- **Human escalation.** A warm transfer to an advisor, not only a booked callback.
- **Authentication and consent records.** Verified identity before any account-specific talk, and a stored audit trail of consent.
- **Monitoring.** p50 and p95 reply latency per stage, false-interruption rate, tool error rate, and the scenario evals run on every prompt or model change, plus review of real call transcripts.
- **Voice polish.** A pronunciation dictionary for product names, noise cancellation on the input, and a fallback text-to-speech so a provider failure is never a silent agent.
- **More languages.** Saaras already detects them; each needs a matching Bulbul persona and a prompt pass.
