# Sarathi: a voice agent that sells credit cards

A real-time voice agent that sells credit cards. Open the web app, press **Talk to Sarathi**, and speak
in English, Hindi or one of nine other Indian languages. There is no fixed script: start with what you
need, a card you already hold, a question or a doubt. She pitches one card, explains fees, rewards and
eligibility, handles objections, and either starts an application or books a callback.

The speech and language models are all Sarvam's.

The live app is a concept demo for HDFC Bank's credit cards. The bank is a setting, not code, and
two bank folders are included:

| Bank folder | What it is |
|---|---|
| `hdfc_concept` (what the live app runs) | An independent concept demo for HDFC Bank's credit cards. **Not affiliated with, endorsed by or operated by HDFC Bank.** Card details are sample data taken from public pages on hdfc.bank.in on 13 December 2026 and may be out of date. The page carries a standing notice, the agent says it is a concept demo in its first sentence and whenever asked, no real application is created, and search engines are asked not to index it. It is styled in the bank's navy and red and the header carries the bank's mark, so the concept reads as what it proposes; that is the author's choice, not a licence from the bank. The advisor is called Sarathi, and the cards are drawn stand-ins, not the bank's artwork. |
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
- **Architecture note, one page:** [docs/architecture-note.pdf](docs/architecture-note.pdf)
- **Stack:** Sarvam Saaras v4 (speech to text), Sarvam 105B (conversation and tool calls) and Sarvam
  Bulbul v4 Flash and v3 (text to speech), orchestrated by LiveKit Agents (open source), with a Next.js front end.

## Architecture

![Architecture: the customer's speech goes through Saaras v4, Sarvam 105B and Bulbul inside the LiveKit Agents harness, with tools in plain code](docs/architecture.svg)

Three processes:

| Piece | Where it runs | What it does |
|---|---|---|
| `web/` Next.js app | Vercel | The page, and one server route that issues a short-lived room token. No API key ever reaches the browser. |
| LiveKit Cloud room | LiveKit Cloud | Carries audio both ways over WebRTC, plus the transcript and small data messages. |
| `agent/` Python worker | LiveKit Cloud agents, Mumbai region | Joins each room and runs the pipeline above. All Sarvam calls are made from here. |

### Which model does what, and why

| Job | Model | Why this one |
|---|---|---|
| Speech to text and turn detection | `saaras:v4` (realtime) | Handles Indian-language and English code-mixing in one utterance (`codemix` mode keeps English words in Latin script), and its server-side voice detection tells the pipeline when the customer started and stopped. Its language auto-detect settles on one language per stream, so the harness pins the language once it is known (see Languages). |
| Conversation and tool calling | `sarvam-105b-conversations` | Sarvam's variant tuned for real-time voice dialogue. It runs without a reasoning step, so the first token arrives fast. One setting (`LLM_PROVIDER`) swaps it for another model to compare, while speech stays on Sarvam. |
| Text to speech | `bulbul:v4-flash`, and `bulbul:v3` for four languages | One female voice per reply language, switched between replies (`agent/voices.py`). The default, `simran_enhi_customer`, is a code-mixed English+Hindi persona. Bulbul v4 voices are tied to a language and it has no female Tamil or Punjabi voice and no Malayalam or Odia voice, so those four use Bulbul v3. |
| Naming the language of Roman-letter text | Sarvam language identification (`text-lid`) | Called only when a transcript is in Roman letters and does not read as English. It names Hindi or Tamil written that way correctly; the script of the text settles every other case in code. |
| Post-call CRM note | `sarvam-105b` | Not on the live audio path, so the larger general model is fine. It only writes the judgement fields; the outcome itself comes from recorded facts. |
| Card recommendation, eligibility, phone validation, callback slots | No model: plain code | These must be explainable and repeatable. Same inputs, same answer. |
| FAQ retrieval | No model: BM25 keyword ranking | About 40 entries. The LLM writes the search query in English whatever language the customer spoke, so a keyword ranker is enough and adds no network hop. |

### Model versus agent

The LLM only reads text and writes text, or a request to call a tool. Everything else that makes this
an agent is around it:

- **Harness: LiveKit Agents.** Streams audio in and out, chains the three models, handles interruptions
  (the customer can talk over Sarathi), executes the tool calls the LLM asks for, and keeps the history.
- **Tools** (`agent/sales_agent.py`). Eight functions. The LLM decides *when* to call one and with what
  arguments; the tool decides *what is true*, and hands back short ready-made sentences so the reply
  stays brief.
- **When a recommendation is due.** Decided in code. Once a customer states a need ("upgrade",
  "cashback", "travel") and no card has been suggested, the model is required to call the card rules
  for that step (`states_a_need` in `agent/turns.py`). Left to itself it sometimes asked another question.
- **Turn-taking.** The pipeline waits one second of silence before replying, and holds the reply longer
  when the caller's words end on "and" or "uh" (`looks_unfinished`), then answers the whole sentence.
- **Knowledge** (`agent/tenants/<bank>/`). The card catalogue is rendered into the prompt, because it is needed on
  almost every turn. The FAQ sits behind a tool.
- **State** (`CallState`). Facts the customer gives are remembered across tools, so the eligibility
  check already knows the income mentioned earlier.
- **Language choice.** Code, not the model, decides which of eleven languages to answer in, from the
  script of the customer's last transcript, and switches the voice and the listening language to match.
- **Guardrails**, enforced in code as well as in the prompt (next section).

## How the five scenarios are covered

| Scenario | How |
|---|---|
| Pitch a card on needs and profile | No fixed script. `recommend_card` needs any one fact: what they spend on, what they want (an upgrade, cashback, travel benefits, fuel savings, a low fee, a first card), a card they already hold, or their income. The rules score the cards on all of it and drop any the customer cannot hold. An upgrade is a step up in tier; a premium card is pitched with its income bar stated. With nothing known, the tool tells the model to ask one open question instead of pitching a default. |
| Features, fees, rewards, eligibility | `explain_card` returns one short sentence per thing asked, two at most. `check_eligibility` gives an indicative result and never a promise. |
| Objections | A short playbook in the prompt (fee, existing card, CIBIL score, debt, hidden charges, "is this a scam", busy, not interested): acknowledge, one fact, a light question, two attempts at most. |
| Capture interest and details | `save_lead` or `schedule_callback`. The number is read back first, and the lead is saved only with explicit consent. |
| FAQ knowledge base | `agent/tenants/<bank>/faq.json` through `search_faq`. If nothing matches, the tool tells the model to say so and offer a callback. |

After each call, the console shows a CRM-style summary: outcome, interest level, needs, objections and next step.

### Languages

Sarathi answers in English, Hindi, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil
and Telugu. A language is on the list only if all three stages were checked for it against Sarvam's
live APIs.

- **Which language to answer in** is decided in code. Saaras writes each language in its own script and
  leaves English words in Latin, so Tamil letters mean Tamil. Hindi and Marathi share a script: the
  transcriber's label settles it, or a few common Marathi words in typed text.
- **Asking for a language by name** works at once, in any language: "Can you talk in Hindi?", "Hindi
  mein baat karo", "தமிழ் please". The reply to that very sentence is in the language asked for, and it
  stays there until the customer asks for another or starts speaking one.
- **Speech that arrives in Roman letters.** On one continuous stream, which is what a call is, Saaras's
  auto-detect settles on a language and then writes every other one as "English" in Roman letters
  ("Enakku travel-ku oru credit card vendum"). In one probe this happened to a call that opened in
  Tamil. Roman-letter Hindi is recognised from its own common words, with no network call. Any other
  Roman-letter transcript that does not read as English is sent to Sarvam's language identifier. The
  reply is given in that language and the stream is pinned to it for the rest of the call. Back in
  English, the stream returns to auto-detect.
- **Which voice speaks** is a table, one entry per language (`agent/voices.py`). Each was checked three
  ways: the API accepts the voice for that language, its pitch measures in the female range so the advisor
  stays one persona, and Saaras transcribes the speech back correctly.
- **Chosen before the call, and changed during it.** The language picked on the landing page is
  what the call opens in: the page sends the code as a participant attribute, `web/app/api/token/route.ts`
  matches it against the eleven and passes it on as the agent's dispatch metadata, and the agent reads it
  from `ctx.job.metadata` before its first word. English keeps the fixed greeting, spoken straight by the
  voice model so the AI disclosure is word for word; any other language is opened by the model instead,
  with that same disclosure spelled out in its instructions (`open_in` in `agent/agent.py`). During the
  call a language button does the same thing over an RPC, someone who cannot follow what is being
  spoken cannot ask for another language out loud, so the names are written in their own scripts.
- **On the landing page, before any call.** The headline retypes itself through all eleven
  translations, and one line, "Sarathi can talk in 11 languages today", can be heard in whichever a visitor
  picks, in that language's own voice. The eleven clips are generated once by
  `python make_language_clips.py` from `web/lib/languages.json` and served as files from
  `web/public/voices/`, so the page makes no API call and plays with no wait. The sentences and the
  clips live in one file: edit a `say` line, re-run the script for that language, and read it back with
  `python evals/check_language_clips.py`. Every clip was checked that way on 13 December 2026; each
  came back correct, with "11" spoken as the language's own word for eleven.
- **What that does not show.** Whether the speech sounds natural to a native speaker. Synthesized test
  callers are also cleaner than a person on a phone line. The eleven written translations on the
  landing page have not been read by a native speaker of each language.

### Sharing a statement (optional)

A customer who is not sure where they spend can press **Share a statement** during the call. The page
explains what will happen before anything is sent; the customer then picks a file or the synthetic
sample. The agent reduces it to monthly totals by category and picks the card in code from the top
category. The page shows the full breakdown; Sarathi says only three things: the biggest category, the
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
- **AI disclosure.** The opening line is fixed text, not generated, and says Sarathi is an AI assistant.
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

### What testing against the real models showed

Each row is something that went wrong without any error being raised. All were fixed in the harness
rather than by changing model. The last five came from spoken tests, one of them a call by a person.

| What happened | Fix |
|---|---|
| The model filled unknown tool arguments with the string `"null"`, and sent numbers and booleans as text. The framework's schema check rejected the call. | Optional arguments accept text and are cleaned in code (`_clean` in `sales_agent.py`). A regression test pins the exact arguments seen. |
| Told to "mirror the customer's language", it once answered an English speaker in Hindi. | The reply language is decided in code from the script of the customer's transcript and written into the prompt on every request (`llm_node`, `reply_language_for`). |
| It read out everything a tool returned, so pitches ran to 80 words. | The recommendation tool returns two short points, a one-clause fee and its own brief. A repeat recommendation of the same card returns "unchanged, do not pitch again". |
| A greeting that mixed English and Hindi made it drop Hindi words into English replies. | The fixed greeting is English only. |
| For the call summary, `sarvam-105b` wrote almost-JSON with sentence values left unquoted. | The summary request uses JSON mode, and the parser repairs unquoted values as a second line of defence. |
| Given a loosely worded fee line, it told a customer that "both" the joining and yearly fees were waived by spending. | The fee line now reads "X to join, then Y a year; the yearly fee is waived if you spend Z", the prompt states the rule, and a test pins the wording. |
| A customer opened with the card they already hold and asked to upgrade it. The agent kept asking where they spend: the tool required a spending category, and the prompt was a fixed funnel. | The tool takes any one fact, the rules handle an upgrade and other stated wants, the prompt has no fixed order, and the harness requires the recommendation step once a need is stated. The call is now a scripted scenario, word for word. |
| The agent answered 0.25 s after the caller went quiet and cut in on a mid-sentence pause. | It waits one second, and holds longer when the words end on a connector such as "and". A spoken test replays the pause. Replies now begin about two seconds after the caller's last word. |
| A tester said "Hindi mein baat karo" and was told the agent could only speak English. Their Hindi then showed up in Roman letters for several turns before the call switched. | A language named in a short message is acted on in code on that reply and kept. Roman-letter Hindi is recognised locally instead of waiting on a network call. The prompt lists the languages and forbids claiming English only. |
| On a live stream, Saaras's language auto-detect settled on one language and wrote Hindi and Tamil speech in Roman letters. | Roman-letter text that does not read as English goes to Sarvam's language identifier, and the stream is pinned to that language. |
| Given a customer whose words arrived in Roman letters, the model answered in Roman-letter Hindi. | The prompt states for that case that the reply must be in the language's own script. |
| Bulbul v4 Flash has no female Tamil or Punjabi voice and no Malayalam or Odia voice. | Those four languages are spoken by Bulbul v3; the rest by a v4 voice for that language. |
| Asked about a card by name, the model recited the card sheet: one answer ran to 566 characters. Ordinary pitches ran to 25 seconds and more. | `explain_card` and `recommend_card` hand back one reason and the fee as finished sentences. Pitches are now about 300 characters. |
| When a statement was shared, the model was told to call the recommendation tool. Mid-way through its own questions it asked for the customer's income again instead and never mentioned the statement. When it did call the tool, the reply ran to about 80 words. | The card is now picked in code when a statement arrives (`after_statement` in `sales_agent.py`). The model is handed two ready sentences and one benefit to say, which brings the reply to about 50 words, and a scripted scenario covers it. |
| On an iPhone on loudspeaker the agent's own voice leaked back into the microphone, and speech-to-text wrote it down as the caller's words ("Moneyback.", "Millennia."). Each one cut the agent off mid-sentence and was then answered, and breaths came through as words. A synthetic caller that feeds the agent's voice back at about -18 dB and breathes every three seconds reproduced it: five phantom turns, and every reply cut short. | `echo.py` screens what is heard before the framework sees it. Words that began while the agent talked and repeat what it just said are dropped. While it talks, only three words of the caller's own, or "sorry", "wait" or "ruko", louder than its echo, can cut in. One or two words far quieter than the caller's voice are taken for a breath. The same call on the live agent then passed: no phantom turns, no replies to things not said, and a "Sorry, wait" stopped it in about a second. |

There are three layers of checks:

- **165 offline tests** for the rules, tools, language choice, turn-taking, echo screening and
  statement parsing.
- **31 scripted scenarios in text** against the real LLM (`agent/evals/run_scenarios.py`): the five
  required scenarios, one per language, Roman-letter Hindi and Tamil, asking for Hindi or Tamil by
  name, and calls that start from an existing card, a question, a named card, a stated want, a
  request to apply, an objection and a vague opener. The two latest full runs on the HDFC concept
  folder passed 29 and 28 of 31. Almost every miss was a reply over the length limit, some by one or
  two characters; the other, a request to apply, passed twice when re-run.
- **15 scripted spoken calls** (`agent/evals/voice_call.py`). A synthetic caller joins a real call and
  speaks synthesized sentences into it as a microphone would. All eleven languages passed a spoken
  call, as did a mid-call switch from English to Hindi. On the final build the call that asks for
  Hindi in English was run and passed. The English, Hindi and Tamil calls and the two pause tests
  were last run one build earlier, and the other eight language calls on the build before the
  turn-taking change. Each spoken call costs about ₹2 to ₹4 of Sarvam credit.
- **A noisy spoken call** (`agent/evals/noisy_call.py`): the same synthetic caller as if on a phone's
  loudspeaker, with the agent's own voice fed back into its microphone, a breath every three seconds,
  and an interruption in the middle of an answer. It counts words the agent heard that were never
  said, replies to nothing, and pauses mid-sentence. Each run costs about ₹5 of Sarvam credit.

The model is not deterministic, so results differ slightly between runs, which is why all of these
are meant to be re-run after every prompt or model change. The most common miss is a reply a few
percent over the length limit.

In the spoken calls the agent started speaking about two seconds after the caller's last word: one
second of deliberate wait, then the models. By its own measure it took 1.1 to 1.4 s from judging the
turn over to first audio. Languages on the Bulbul v3 voice are about half a second slower.

## Run it locally

You need Python 3.10+, Node 20+, a [Sarvam](https://dashboard.sarvam.ai) API key and a free
[LiveKit Cloud](https://cloud.livekit.io) project.

```bash
# 1. Agent
cd agent
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env.local                             # fill in SARVAM_API_KEY and the LiveKit values
python -m pytest                                       # 165 offline tests, no keys needed
python evals/run_scenarios.py                          # scripted customers, in text, against the real LLM
python evals/voice_call.py english tamil               # spoken calls by a synthetic caller; needs the agent running
python evals/check_language_clips.py                   # reads back the landing page's spoken clips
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
  voices.py         which Sarvam voice speaks each reply language
  language_id.py    asks Sarvam which language a piece of Roman-letter text is in
  turns.py          has the caller finished, and is a recommendation due
  leads.py          phone validation, callback slots, lead store (JSONL or Upstash Redis)
  summary.py        post-call CRM note
  ui.py             event channel from agent to page
  tests/            offline tests, including a real session driven by a scripted model
  evals/            scripted customers against the real LLM, in text and as spoken calls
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
