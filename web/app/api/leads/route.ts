/**
 * POST /api/leads  { passcode }
 *
 * A minimal stand-in for the CRM screen a sales team would use: the latest
 * leads, callbacks, opt-outs and call summaries the agent has written.
 * Protected by a passcode, and phone numbers are masked even then.
 */

import { timingSafeEqual } from 'node:crypto';
import { NextRequest, NextResponse } from 'next/server';

const KEY = 'advisor:records';

function samePasscode(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function POST(request: NextRequest) {
  const expected = process.env.LEADS_PASSCODE;
  if (!expected) {
    return NextResponse.json(
      { error: 'The leads view is switched off (no LEADS_PASSCODE set).' },
      { status: 404 },
    );
  }
  const body = (await request.json().catch(() => ({}))) as { passcode?: string };
  if (!body.passcode || !samePasscode(body.passcode, expected)) {
    return NextResponse.json({ error: 'Wrong passcode.' }, { status: 401 });
  }

  const url = process.env.UPSTASH_REDIS_REST_URL;
  const token = process.env.UPSTASH_REDIS_REST_TOKEN;
  if (!url || !token) {
    return NextResponse.json({
      configured: false,
      records: [],
      note: 'No shared store is configured, so the agent is writing leads to its local file (agent/data/leads.jsonl).',
    });
  }

  const res = await fetch(url.replace(/\/$/, ''), {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(['LRANGE', KEY, '0', '199']),
    cache: 'no-store',
  });
  if (!res.ok) {
    return NextResponse.json({ error: `The lead store answered ${res.status}.` }, { status: 502 });
  }
  const { result } = (await res.json()) as { result: string[] };
  const records = (result ?? []).flatMap((line) => {
    try {
      const r = JSON.parse(line) as Record<string, unknown>;
      if (typeof r.phone === 'string') r.phone = '••••••' + r.phone.slice(-4);
      return [r];
    } catch {
      return [];
    }
  });
  return NextResponse.json({ configured: true, records });
}
