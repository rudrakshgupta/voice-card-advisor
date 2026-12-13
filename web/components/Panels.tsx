'use client';

import type { ReactNode } from 'react';
import { BRAND } from '@/lib/brand';
import { type CallInfo, type Summary, median } from '@/lib/events';

/* ------------------------------------------------------------------ helpers */

const inr = (n: number) => '₹' + n.toLocaleString('en-IN');
const secs = (n?: number) => (n === undefined || n === null ? '–' : `${n.toFixed(2)} s`);
const words = (s: string) => s.replace(/_/g, ' ');

const LANGUAGES: Record<string, string> = {
  'en-IN': 'English',
  'hi-IN': 'Hindi',
  'bn-IN': 'Bengali',
  'ta-IN': 'Tamil',
  'te-IN': 'Telugu',
  'mr-IN': 'Marathi',
  'gu-IN': 'Gujarati',
  'kn-IN': 'Kannada',
  'ml-IN': 'Malayalam',
  'pa-IN': 'Punjabi',
  'od-IN': 'Odia',
  'or-IN': 'Odia',
};

const FEE_LABELS: Record<string, string> = {
  no_fee: 'wants no annual fee',
  ok_if_value: 'fine if benefits cover it',
  premium_ok: 'open to a premium card',
};

const DISPOSITIONS: Record<string, string> = {
  application_started: 'Application started',
  callback_scheduled: 'Callback scheduled',
  pitched_no_commitment: 'Pitched, no commitment yet',
  do_not_call: 'Asked not to be called',
  no_pitch: 'Ended before a pitch',
};

function Panel({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-white p-4">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

const Empty = ({ children }: { children: ReactNode }) => <p className="text-sm text-muted">{children}</p>;

/* ------------------------------------------------------------------ pipeline */

type Stage = 'stt' | 'llm' | 'tts' | null;

export function Pipeline({ call, stage }: { call: CallInfo; stage: Stage }) {
  const last = call.turns[call.turns.length - 1];
  const med = median(call.turns.map((t) => t.e2e).filter((v): v is number => typeof v === 'number'));
  const cfg = call.config;

  const steps: { key: Stage; name: string; job: string; time?: string }[] = [
    {
      key: 'stt',
      name: cfg?.stt ?? 'saaras:v4',
      job: 'Speech to text',
      time: secs(call.userTurn?.transcription_delay),
    },
    {
      key: 'llm',
      name: cfg?.llm ?? 'sarvam-105b-conversations',
      job: 'Decides what to say, calls tools',
      time: secs(last?.llm_ttft),
    },
    {
      key: 'tts',
      // The voice model can change mid-call: some languages are spoken by Bulbul v3.
      name: call.replyLanguage?.tts ?? cfg?.tts ?? 'bulbul:v4-flash',
      job: 'Text to speech',
      time: secs(last?.tts_ttfb),
    },
  ];

  return (
    <section className="rounded-xl border border-line bg-white p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">
          How each reply is made
        </h2>
        <p className="text-sm text-muted">
          Reply delay, last turn: <span className="font-medium text-ink tabular-nums">{secs(last?.e2e)}</span>
          {med !== undefined && (
            <>
              {' '}
              · median <span className="font-medium text-ink tabular-nums">{secs(med)}</span> over{' '}
              {call.turns.length} turns
            </>
          )}
        </p>
      </div>
      <ol className="mt-3 grid gap-2 sm:grid-cols-[auto_1fr_1fr_1fr_auto] sm:items-stretch">
        <li className="flex items-center rounded-lg bg-paper px-3 py-2 text-sm text-muted">You speak</li>
        {steps.map((s) => (
          <li
            key={s.key}
            className={`rounded-lg border px-3 py-2 transition-colors ${
              stage === s.key ? 'border-accent bg-accent-soft' : 'border-line bg-white'
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[13px] font-medium text-ink">{s.name}</span>
              <span className="text-xs tabular-nums text-muted">{s.time}</span>
            </div>
            <div className="text-xs text-muted">{s.job}</div>
          </li>
        ))}
        <li className="flex items-center rounded-lg bg-paper px-3 py-2 text-sm text-muted">You hear {BRAND.advisor}</li>
      </ol>
      <p className="mt-2 text-xs text-muted">
        Tools the LLM can call: card recommendation rules, card facts, eligibility rules, FAQ search, lead store, callback
        booking, do-not-call list.
        {cfg && (
          <>
            {' '}
            Voice: {call.replyLanguage?.voice ?? cfg.voice}. Lead store: {cfg.lead_store}.
            {cfg.languages && <> Replies in {cfg.languages.length} languages: {cfg.languages.join(', ')}.</>}
          </>
        )}
      </p>
    </section>
  );
}

/* ------------------------------------------------------------------ right column */

function Profile({ call }: { call: CallInfo }) {
  const p = call.profile;
  const rows: [string, string][] = [];
  if (p.primary_spend) rows.push(['Main spend', words(String(p.primary_spend))]);
  if (p.monthly_income) rows.push(['Monthly income', inr(Number(p.monthly_income))]);
  if (p.employment) rows.push(['Employment', words(String(p.employment))]);
  if (p.fee_preference)
    rows.push(['Annual fee', FEE_LABELS[String(p.fee_preference)] ?? String(p.fee_preference)]);
  if (p.travels_internationally !== undefined)
    rows.push(['Travels abroad', p.travels_internationally ? 'yes' : 'no']);
  if (p.has_credit_history !== undefined)
    rows.push(['Credit history', p.has_credit_history ? 'yes' : 'none yet']);
  if (p.existing_card) rows.push(['Holds', String(p.existing_card)]);
  if (p.current_credit_limit) rows.push(['Current limit', inr(Number(p.current_credit_limit))]);
  if (p.looking_for) rows.push(['Wants', words(String(p.looking_for))]);
  if (p.age) rows.push(['Age', String(p.age)]);
  if (p.credit_score) rows.push(['Credit score', String(p.credit_score)]);
  if (call.language) rows.push(['Speaking', LANGUAGES[call.language] ?? call.language]);
  if (call.replyLanguage) {
    rows.push(['Replying in', call.replyLanguage.name]);
    const listening = call.replyLanguage.listening;
    if (listening) rows.push(['Listening for', listening === 'auto' ? 'any language' : (LANGUAGES[listening] ?? listening)]);
  }

  return (
    <Panel title={`What ${BRAND.advisor} has learned`}>
      {rows.length === 0 ? (
        <Empty>Fills in as the customer answers.</Empty>
      ) : (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted">{k}</dt>
              <dd className="font-medium text-ink">{v}</dd>
            </div>
          ))}
        </dl>
      )}
    </Panel>
  );
}

function Recommended({ call }: { call: CallInfo }) {
  const r = call.recommendation;
  const e = call.eligibility;
  const eligibilityLabel: Record<string, string> = {
    likely_eligible: 'Likely eligible',
    need_more_info: 'Needs more information',
    not_eligible: 'Not eligible',
  };
  return (
    <Panel title="Recommended card">
      {!r?.recommended_card ? (
        <Empty>Appears once the main spending category is known.</Empty>
      ) : (
        <div>
          <div className="rounded-lg bg-ink px-4 py-3 text-white">
            <div className="text-base font-semibold">{r.recommended_card.name}</div>
            <div className="text-sm text-white/70">{r.recommended_card.tagline}</div>
          </div>
          <ul className="mt-3 space-y-1.5 text-sm text-ink">
            {(r.why_it_fits ?? []).map((w) => (
              <li key={w} className="flex gap-2">
                <span aria-hidden className="mt-[7px] size-1.5 shrink-0 rounded-full bg-accent" />
                <span>{w}</span>
              </li>
            ))}
          </ul>
          {r.fees && <p className="mt-2 text-sm text-muted">{r.fees}</p>}
          {r.ruled_out && (
            <p className="mt-2 text-sm text-muted">
              {r.ruled_out.name} was ruled out: {r.ruled_out.because.join('; ')}.
            </p>
          )}
          {r.runner_up && <p className="mt-2 text-sm text-muted">Runner-up: {r.runner_up.name}</p>}
          {e && e.status !== 'unknown_card' && (
            <p className="mt-3 rounded-lg bg-paper px-3 py-2 text-sm">
              <span className="font-medium text-ink">
                {e.card}: {eligibilityLabel[e.status]}
              </span>
              {e.reasons?.length ? <span className="text-muted"> ({e.reasons.join('; ')})</span> : null}
              <span className="block text-xs text-muted">Indicative only, subject to verification.</span>
            </p>
          )}
        </div>
      )}
    </Panel>
  );
}

function Outcome({ call }: { call: CallInfo }) {
  const nothing = !call.lead && !call.callback && !call.doNotCall;
  return (
    <Panel title="Captured in the CRM">
      {nothing && <Empty>A lead or callback appears here when the customer agrees to one.</Empty>}
      <div className="space-y-2 text-sm">
        {call.lead && (
          <div className="rounded-lg border border-good/30 bg-good-soft px-3 py-2">
            <div className="font-medium text-ink">Application started · {call.lead.reference}</div>
            <div className="text-muted">
              {call.lead.name} · {call.lead.phone_masked}
              {call.lead.card ? ` · ${call.lead.card}` : ''} · consent recorded
            </div>
          </div>
        )}
        {call.callback && (
          <div className="rounded-lg border border-good/30 bg-good-soft px-3 py-2">
            <div className="font-medium text-ink">Callback booked · {call.callback.reference}</div>
            <div className="text-muted">
              {call.callback.name} · {call.callback.phone_masked} · {call.callback.slot}
            </div>
          </div>
        )}
        {call.doNotCall && (
          <div className="rounded-lg border border-line bg-paper px-3 py-2 font-medium text-ink">
            Added to the do-not-call list
          </div>
        )}
      </div>
    </Panel>
  );
}

function ActivityLog({ call }: { call: CallInfo }) {
  return (
    <Panel title="Tool calls" aside={<span className="text-xs text-muted">newest first</span>}>
      {call.activity.length === 0 ? (
        <Empty>Each tool the LLM calls is listed here with its arguments.</Empty>
      ) : (
        <ul className="max-h-64 space-y-2 overflow-y-auto pr-1 text-sm">
          {call.activity.map((a) => (
            <li key={a.id} className="flex gap-2">
              <span
                aria-hidden
                className={`mt-[7px] size-1.5 shrink-0 rounded-full ${a.ok ? 'bg-accent' : 'bg-bad'}`}
              />
              <div className="min-w-0">
                <div className={a.kind === 'tool' ? 'font-mono text-[13px] text-ink' : 'text-ink'}>
                  {a.title}
                  {!a.ok && a.kind === 'tool' ? ' (returned an error)' : ''}
                </div>
                {a.detail && <div className="break-words text-xs text-muted">{a.detail}</div>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function Insights({ call }: { call: CallInfo }) {
  return (
    <div className="space-y-4">
      <Profile call={call} />
      <Recommended call={call} />
      <Outcome call={call} />
      <ActivityLog call={call} />
    </div>
  );
}

/* ------------------------------------------------------------------ call summary */

export function SummaryCard({ summary }: { summary: Summary }) {
  return (
    <section className="rounded-xl border border-accent/40 bg-accent-soft p-4">
      <h2 className="text-[13px] font-semibold uppercase tracking-wide text-accent">
        Call summary for the CRM
      </h2>
      <p className="mt-2 text-base font-semibold text-ink">
        {DISPOSITIONS[summary.disposition] ?? words(summary.disposition)}
        {summary.interest_level ? ` · ${summary.interest_level} interest` : ''}
      </p>
      {summary.summary && <p className="mt-1 text-sm text-ink">{summary.summary}</p>}
      <dl className="mt-3 space-y-1.5 text-sm">
        {summary.customer_needs && (
          <div>
            <dt className="inline text-muted">Needs: </dt>
            <dd className="inline text-ink">{summary.customer_needs}</dd>
          </div>
        )}
        {summary.objections && summary.objections.length > 0 && (
          <div>
            <dt className="inline text-muted">Objections: </dt>
            <dd className="inline text-ink">{summary.objections.join('; ')}</dd>
          </div>
        )}
        {summary.next_step && (
          <div>
            <dt className="inline text-muted">Next step: </dt>
            <dd className="inline text-ink">{summary.next_step}</dd>
          </div>
        )}
        {summary.recommended_card && (
          <div>
            <dt className="inline text-muted">Card: </dt>
            <dd className="inline text-ink">{summary.recommended_card}</dd>
          </div>
        )}
      </dl>
      <p className="mt-3 text-xs text-muted">
        The outcome comes from what the tools recorded. The notes are written by sarvam-105b from the
        transcript.
      </p>
    </section>
  );
}
