/**
 * Everything the agent tells the page, apart from audio and transcript.
 * The agent sends small JSON messages on the LiveKit text-stream topic below
 * (see agent/ui.py); this file turns that stream into the page's state.
 */

export const UI_TOPIC = 'advisor.ui';

export type CardRef = { id: string; name: string; tagline: string };

export type Recommendation = {
  recommended_card: CardRef | null;
  why_it_fits?: string[];
  fees?: string;
  welcome_benefit?: string;
  runner_up?: CardRef | null;
  ruled_out?: { name: string; because: string[] };
  worth_asking_next?: string;
};

export type Eligibility = {
  card?: string;
  status: 'likely_eligible' | 'need_more_info' | 'not_eligible' | 'unknown_card';
  reasons?: string[];
  ask_customer_for?: string[];
  suggest_instead?: CardRef;
};

export type Activity = {
  id: number;
  kind: 'tool' | 'faq';
  title: string;
  detail?: string;
  ok: boolean;
};

export type StatementInfo = {
  status: 'reading' | 'done' | 'failed';
  reason?: string;
  months?: number;
  period?: string | null;
  transactions?: number;
  monthly_spend?: number;
  annual_spend?: number;
  categories?: { key: string; label: string; monthly: number; share: number }[];
  top?: string;
};

export type Latency = { e2e?: number; llm_ttft?: number; tts_ttfb?: number };

export type Summary = {
  disposition: string;
  ended_by?: string;
  recommended_card?: string | null;
  lead_reference?: string | null;
  callback_slot?: string | null;
  interest_level?: string;
  customer_needs?: string;
  objections?: string[];
  next_step?: string;
  summary?: string;
  language?: string;
};

export type CallInfo = {
  config?: {
    stt: string;
    llm: string;
    tts: string;
    voice: string;
    /** Names of the languages the agent can answer in. */
    languages?: string[];
    summary_model: string;
    lead_store: string;
    max_call_seconds: number;
  };
  profile: Record<string, string | number | boolean>;
  recommendation?: Recommendation;
  eligibility?: Eligibility;
  lead?: { reference: string; name: string; phone_masked: string; card?: string | null };
  callback?: { reference: string; name: string; phone_masked: string; slot: string };
  doNotCall: boolean;
  statement?: StatementInfo;
  activity: Activity[];
  turns: Latency[];
  userTurn?: { transcription_delay?: number; end_of_turn_delay?: number };
  language?: string;
  /** The language chosen in code for the reply, and the voice switched to for it. */
  replyLanguage?: { code: string; name: string; voice: string; tts: string; listening?: string };
  error?: { stage: string; hint: string; detail?: string; recoverable: boolean };
  ending?: string;
  summary?: Summary;
};

export const emptyCall: CallInfo = { profile: {}, doNotCall: false, activity: [], turns: [] };

type AgentEvent = { type: string; [key: string]: unknown };
export type Action =
  { kind: 'reset' } | { kind: 'event'; event: AgentEvent } | { kind: 'summary'; summary: Summary };

let nextId = 1;

function prettyArgs(raw: string): string {
  try {
    const args = JSON.parse(raw) as Record<string, unknown>;
    return Object.entries(args)
      .filter(([, v]) => v !== null && v !== '' && v !== undefined)
      .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${String(v)}`)
      .join(' · ');
  } catch {
    return raw;
  }
}

export function reduce(state: CallInfo, action: Action): CallInfo {
  if (action.kind === 'reset') return { ...emptyCall, profile: {}, activity: [], turns: [] };
  if (action.kind === 'summary') return { ...state, summary: action.summary };

  const e = action.event;
  switch (e.type) {
    case 'config':
      return { ...state, config: e as unknown as CallInfo['config'] };
    case 'profile':
      return { ...state, profile: { ...state.profile, ...(e.profile as CallInfo['profile']) } };
    case 'recommendation':
      return { ...state, recommendation: e as unknown as Recommendation };
    case 'eligibility':
      return { ...state, eligibility: e as unknown as Eligibility };
    case 'lead':
      return { ...state, lead: e as unknown as CallInfo['lead'] };
    case 'callback':
      return { ...state, callback: e as unknown as CallInfo['callback'] };
    case 'dnc':
      return { ...state, doNotCall: true };
    case 'statement':
      return { ...state, statement: e as unknown as StatementInfo };
    case 'language':
      return { ...state, language: String(e.code) };
    case 'reply_language':
      return { ...state, replyLanguage: e as unknown as CallInfo['replyLanguage'] };
    case 'latency':
      return { ...state, turns: [...state.turns, e as Latency] };
    case 'latency_user':
      return { ...state, userTurn: e as CallInfo['userTurn'] };
    case 'error':
      return { ...state, error: e as unknown as CallInfo['error'] };
    case 'ending':
      return { ...state, ending: String(e.reason) };
    case 'summary':
      return { ...state, summary: e as unknown as Summary };
    case 'tool': {
      const item: Activity = {
        id: nextId++,
        kind: 'tool',
        title: String(e.name),
        detail: prettyArgs(String(e.args ?? '')),
        ok: Boolean(e.ok),
      };
      return { ...state, activity: [item, ...state.activity].slice(0, 30) };
    }
    case 'faq': {
      const matches = (e.matches as string[]) ?? [];
      const item: Activity = {
        id: nextId++,
        kind: 'faq',
        title: matches.length ? `Knowledge base: ${matches[0]}` : 'Knowledge base: no match',
        detail: `searched “${String(e.query)}”`,
        ok: matches.length > 0,
      };
      return { ...state, activity: [item, ...state.activity].slice(0, 30) };
    }
    default:
      return state;
  }
}

export function median(values: number[]): number | undefined {
  if (!values.length) return undefined;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}
