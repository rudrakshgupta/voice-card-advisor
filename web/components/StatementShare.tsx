'use client';

import { type ChangeEvent, useRef, useState } from 'react';
import { BRAND } from '@/lib/brand';
import type { StatementInfo } from '@/lib/events';
import type { VoiceCall } from './useVoiceCall';

const MAX_BYTES = 5 * 1024 * 1024;
const inr = (n: number) => '₹' + n.toLocaleString('en-IN');

/**
 * Optional: the customer lets the advisor read a card or bank statement to see
 * where they spend. Nothing is sent until the customer has read what will
 * happen and picked a file, and only category totals ever come back.
 */
export function StatementShare({ voice }: { voice: VoiceCall }) {
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const info = voice.call.statement;

  if (info?.status === 'done') return <StatementResult info={info} />;
  if (!voice.live) return null;

  const send = (file: File) => {
    setProblem(null);
    setOpen(false);
    void voice.shareStatement(file);
  };

  const useSample = async () => {
    try {
      const res = await fetch('/sample-statement.csv');
      if (!res.ok) throw new Error();
      send(new File([await res.blob()], 'sample-statement.csv', { type: 'text/csv' }));
    } catch {
      setProblem('The sample statement could not be loaded.');
    }
  };

  const onPick = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (file.size > MAX_BYTES) return setProblem('That file is larger than 5 MB.');
    if (!/\.(pdf|csv|txt)$/i.test(file.name)) return setProblem('Please choose a PDF or CSV statement.');
    send(file);
  };

  return (
    <div className="rounded-2xl border border-line bg-white p-4">
      <p className="text-[13px] font-semibold tracking-wide text-muted uppercase">
        Share a statement · optional
      </p>

      {info?.status === 'reading' ? (
        <p className="mt-2 text-sm text-ink" aria-live="polite">
          {BRAND.advisor} is reading your statement…
        </p>
      ) : !open ? (
        <>
          <p className="mt-2 text-sm text-muted">
            Let {BRAND.advisor} see where you spend, for a sharper suggestion.
          </p>
          <button
            onClick={() => setOpen(true)}
            className="mt-3 rounded-full border border-line px-4 py-2 text-sm font-medium text-ink hover:bg-paper"
          >
            Share a statement
          </button>
        </>
      ) : (
        <div className="mt-2 text-sm">
          <p className="font-medium text-ink">Before you share</p>
          <ul className="mt-1.5 space-y-1.5 text-muted">
            <li>{BRAND.advisor} reads the file once, only to total your spending by category.</li>
            <li>The file is not stored. No transaction, account number or card number is kept or shown.</li>
            <li>This is a demo, so please use the sample statement rather than a real one.</li>
          </ul>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              onClick={useSample}
              className="rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-strong"
            >
              Use the sample statement
            </button>
            <button
              onClick={() => picker.current?.click()}
              className="rounded-full border border-line px-4 py-2 text-sm font-medium text-ink hover:bg-paper"
            >
              Choose my own file
            </button>
            <button onClick={() => setOpen(false)} className="px-2 py-2 text-sm text-muted hover:text-ink">
              Cancel
            </button>
          </div>
          <p className="mt-2 text-xs text-muted">
            PDF or CSV, up to 5 MB. By sharing a file you agree to it being read for this call.
          </p>
          <input ref={picker} type="file" accept=".pdf,.csv,.txt" onChange={onPick} className="hidden" />
        </div>
      )}

      {(problem || info?.status === 'failed') && (
        <p role="alert" className="mt-2 text-sm text-bad">
          {problem ?? info?.reason} You can try another file or carry on without one.
        </p>
      )}
    </div>
  );
}

export function StatementResult({ info }: { info: StatementInfo }) {
  return (
    <div className="rounded-2xl border border-line bg-white p-4">
      <p className="text-[13px] font-semibold tracking-wide text-muted uppercase">From your statement</p>
      <p className="mt-2 text-sm text-ink">
        About <span className="font-semibold">{inr(info.monthly_spend ?? 0)}</span> a month
        {info.period ? `, ${info.period}` : ''}.
      </p>
      <ul className="mt-2 divide-y divide-line text-sm">
        {(info.categories ?? []).map((c) => (
          <li key={c.key} className="flex items-baseline justify-between gap-3 py-1.5">
            <span className="text-ink">{c.label}</span>
            <span className="shrink-0 text-muted tabular-nums">
              {inr(c.monthly)} · {c.share}%
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted">Only these totals were kept. The file itself was not stored.</p>
    </div>
  );
}
