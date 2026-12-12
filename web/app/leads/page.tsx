'use client';

import Link from 'next/link';
import { type FormEvent, useState } from 'react';

type Rec = {
  id: string;
  kind: string;
  created_at: string;
  name?: string;
  phone?: string | null;
  card_name?: string | null;
  slot_label?: string;
  disposition?: string;
  interest_level?: string;
  summary?: string;
  next_step?: string;
};

const KINDS: Record<string, string> = {
  lead: 'Application started',
  callback: 'Callback booked',
  do_not_call: 'Do not call',
  call_summary: 'Call summary',
};

export default function LeadsPage() {
  const [passcode, setPasscode] = useState('');
  const [records, setRecords] = useState<Rec[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const res = await fetch('/api/leads', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ passcode }),
      });
      const data = await res.json();
      if (!res.ok) {
        setRecords(null);
        setMessage(data.error ?? 'Could not load the records.');
      } else {
        setRecords(data.records);
        setMessage(data.note ?? null);
      }
    } catch {
      setMessage('Could not reach the server.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-7">
      <Link href="/console" className="text-sm font-medium text-accent hover:underline">
        ← Back to the console
      </Link>
      <h1 className="mt-3 text-xl font-semibold tracking-tight text-ink">What the agent has recorded</h1>
      <p className="text-sm text-muted">
        Leads, callbacks, opt-outs and call summaries, newest first. This stands in for the bank&apos;s CRM.
        Phone numbers are masked.
      </p>

      <form onSubmit={load} className="mt-4 flex gap-2">
        <label htmlFor="passcode" className="sr-only">
          Passcode
        </label>
        <input
          id="passcode"
          type="password"
          value={passcode}
          onChange={(e) => setPasscode(e.target.value)}
          placeholder="Passcode"
          className="w-56 rounded-full border border-line bg-white px-4 py-2 text-sm focus:border-accent focus:outline-none"
        />
        <button
          type="submit"
          disabled={busy || !passcode}
          className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
        >
          {busy ? 'Loading…' : 'Show records'}
        </button>
      </form>
      {message && <p className="mt-3 text-sm text-muted">{message}</p>}

      {records && records.length === 0 && <p className="mt-5 text-sm text-muted">Nothing recorded yet.</p>}
      {records && records.length > 0 && (
        <div className="mt-5 overflow-x-auto rounded-xl border border-line bg-white">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-xs uppercase tracking-wide text-muted">
              <tr>
                <th className="px-3 py-2 font-semibold">When</th>
                <th className="px-3 py-2 font-semibold">Type</th>
                <th className="px-3 py-2 font-semibold">Customer</th>
                <th className="px-3 py-2 font-semibold">Details</th>
              </tr>
            </thead>
            <tbody>
              {records.map((r) => (
                <tr key={r.id} className="border-b border-line align-top last:border-0">
                  <td className="whitespace-nowrap px-3 py-2 tabular-nums text-muted">
                    {r.created_at?.replace('T', ' ').slice(0, 16)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-medium text-ink">
                    {KINDS[r.kind] ?? r.kind}
                  </td>
                  <td className="px-3 py-2 text-ink">
                    {r.name ?? '–'}
                    {r.phone ? <span className="block text-muted">{r.phone}</span> : null}
                  </td>
                  <td className="px-3 py-2 text-ink">
                    {r.kind === 'call_summary' ? (
                      <>
                        {(r.disposition ?? '').replace(/_/g, ' ')}
                        {r.interest_level ? ` · ${r.interest_level} interest` : ''}
                        {r.summary ? <span className="block text-muted">{r.summary}</span> : null}
                        {r.next_step ? <span className="block text-muted">Next: {r.next_step}</span> : null}
                      </>
                    ) : (
                      <>
                        {r.card_name ?? ''}
                        {r.slot_label ? <span className="block text-muted">{r.slot_label}</span> : null}
                        <span className="block font-mono text-xs text-muted">{r.id}</span>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
