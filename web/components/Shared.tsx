'use client';

import { type FormEvent, type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useMultibandTrackVolume } from '@livekit/components-react';
import type { VoiceCall } from './useVoiceCall';

/** The LiveKit hooks need a browser, so render the call UI only after hydration. */
export function ClientOnly({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const inBrowser = useSyncExternalStore(
    () => () => {},
    () => true,
    () => false,
  );
  return <>{inBrowser ? children : fallback}</>;
}

/** A five-bar level meter driven by the agent's audio. */
export function Orb({
  track,
  speaking,
  listening,
  size = 'md',
}: {
  track: Parameters<typeof useMultibandTrackVolume>[0];
  speaking: boolean;
  listening: boolean;
  size?: 'sm' | 'md' | 'lg';
}) {
  const bands = useMultibandTrackVolume(track, { bands: 5, loPass: 100, hiPass: 600 });
  const levels = bands.length === 5 ? bands : [0, 0, 0, 0, 0];
  const box = { sm: 'size-16', md: 'size-28', lg: 'size-36' }[size];
  const bar = { sm: 'w-1.5', md: 'w-2', lg: 'w-2.5' }[size];
  const base = { sm: 6, md: 10, lg: 12 }[size];
  const range = { sm: 26, md: 46, lg: 58 }[size];
  return (
    <div
      className={`mx-auto flex items-center justify-center rounded-full transition-colors ${
        size === 'sm' ? 'gap-1 shadow-[0_8px_20px_-10px_rgba(27,26,23,0.5)] ring-1 ring-line' : 'gap-1.5'
      } ${box} ${speaking ? 'bg-accent' : listening ? 'bg-accent-soft' : 'bg-paper'}`}
      aria-hidden
    >
      {levels.map((v, i) => (
        <span
          key={i}
          className={`rounded-full transition-[height] duration-75 ${bar} ${
            speaking ? 'bg-white' : 'bg-accent/50'
          }`}
          style={{ height: `${base + Math.min(1, speaking ? v * 1.6 : 0) * range}px` }}
        />
      ))}
    </div>
  );
}

/** The conversation as chat bubbles, with a box to type instead of speaking. */
export function Conversation({
  voice,
  title,
  emptyText,
  className = '',
  corner,
}: {
  voice: VoiceCall;
  title: string;
  emptyText: string;
  className?: string;
  /** Pinned to the bottom-right of the messages. The list keeps clear of it. */
  corner?: ReactNode;
}) {
  const [draft, setDraft] = useState('');
  const bottom = useRef<HTMLDivElement>(null);
  const count = voice.messages.length;

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [count]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    voice.say(draft);
    setDraft('');
  };

  return (
    <section className={`flex flex-col rounded-2xl border border-line bg-white ${className}`}>
      <h2 className="border-b border-line px-4 py-3 text-[13px] font-semibold uppercase tracking-wide text-muted">
        {title}
      </h2>
      <div className="relative min-h-0 flex-1">
      <div className={`h-full space-y-3 overflow-y-auto px-4 pt-4 ${corner ? 'pb-20' : 'pb-4'}`}>
        {count === 0 && <p className="text-sm text-muted">{emptyText}</p>}
        {voice.messages.map((m) => {
          const mine = m.type === 'userTranscript' || (m.type !== 'agentTranscript' && m.from?.isLocal);
          return (
            <div key={m.id} className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-[15px] leading-relaxed ${
                  mine ? 'bg-ink text-white' : 'bg-paper text-ink'
                }`}
              >
                {m.message}
              </div>
            </div>
          );
        })}
        <div ref={bottom} />
      </div>
        {corner && <div className="pointer-events-none absolute right-3 bottom-3">{corner}</div>}
      </div>
      <form onSubmit={onSubmit} className="flex gap-2 border-t border-line p-3">
        <label htmlFor="typed" className="sr-only">
          Type a message
        </label>
        <input
          id="typed"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={!voice.live}
          placeholder={voice.live ? 'Or type here…' : 'Start a call to talk or type'}
          className="min-w-0 flex-1 rounded-full border border-line bg-white px-4 py-2 text-sm text-ink placeholder:text-muted focus:border-accent focus:outline-none disabled:bg-paper"
        />
        <button
          type="submit"
          disabled={!voice.live || !draft.trim()}
          className="rounded-full bg-ink px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
        >
          Send
        </button>
      </form>
    </section>
  );
}
