'use client';

import { RoomAudioRenderer, SessionProvider } from '@livekit/components-react';
import { Insights, Pipeline, SummaryCard } from './Panels';
import { ClientOnly, Conversation, Orb } from './Shared';
import { StatementShare } from './StatementShare';
import { clock, useVoiceCall } from './useVoiceCall';

const TRY_SAYING = [
  'I travel a lot for work',
  'The annual fee is too high',
  'Will applying hurt my CIBIL score?',
  'मुझे fuel के लिए card चाहिए',
  'எனக்கு travel card வேண்டும்',
  'আমার একটা cashback card চাই',
  'What documents do I need?',
  'Call me back tomorrow evening',
];

const STATUS: Record<string, string> = {
  connecting: 'Connecting…',
  initializing: 'Agent is joining…',
  idle: 'Agent is joining…',
  'pre-connect-buffering': 'Agent is joining…',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
};

/**
 * The same call as the customer page, with the machinery visible: which model
 * handled each stage and how long it took, what the agent has learned, every
 * tool call with its arguments, errors by stage, and the CRM summary.
 */
export default function ConsoleApp() {
  return (
    <ClientOnly fallback={<div className="h-96 rounded-xl border border-line bg-white" />}>
      <Console />
    </ClientOnly>
  );
}

function Console() {
  const voice = useVoiceCall();
  const { call, phase, live } = voice;
  const status =
    phase === 'connecting'
      ? 'Connecting…'
      : phase === 'ending'
        ? 'Wrapping up…'
        : phase === 'ended'
          ? 'Call ended'
          : live
            ? voice.failed
              ? 'Agent could not join'
              : (STATUS[voice.agentState] ?? 'Connected')
            : 'Ready';

  return (
    <SessionProvider session={voice.session}>
      <RoomAudioRenderer />
      <div className="flex flex-col gap-4">
        <div className="order-2 lg:order-1">
          <Pipeline call={call} stage={voice.stage} />
        </div>

        <div className="order-1 grid gap-4 lg:order-2 lg:grid-cols-[300px_minmax(0,1fr)_340px]">
          <div className="space-y-4">
            <section className="rounded-xl border border-line bg-white p-5 text-center">
              <Orb
                track={voice.agentTrack}
                speaking={live && voice.agentState === 'speaking'}
                listening={voice.stage === 'stt'}
              />
              <p className="mt-3 text-base font-semibold text-ink" aria-live="polite">
                {status}
              </p>
              <p className="text-sm tabular-nums text-muted">
                {phase === 'idle' || phase === 'connecting' ? 'Voice agent' : clock(voice.seconds)}
                {live && call.config ? ` of ${clock(call.config.max_call_seconds)} max` : ''}
              </p>

              <div className="mt-4 flex justify-center gap-2">
                {phase === 'idle' || phase === 'ended' ? (
                  <button
                    onClick={voice.start}
                    className="rounded-full bg-accent px-6 py-2.5 text-sm font-semibold text-white hover:bg-accent-strong"
                  >
                    {phase === 'ended' ? 'Start a new call' : 'Start call'}
                  </button>
                ) : (
                  <>
                    <button
                      onClick={voice.toggleMic}
                      disabled={!live || voice.micBlocked}
                      aria-pressed={!voice.micOn}
                      className="rounded-full border border-line px-4 py-2.5 text-sm font-medium text-ink hover:bg-paper disabled:opacity-50"
                    >
                      {voice.micBlocked ? 'Mic blocked' : voice.micOn ? 'Mute' : 'Unmute'}
                    </button>
                    <button
                      onClick={voice.end}
                      disabled={!live}
                      className="rounded-full bg-bad px-5 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
                    >
                      End call
                    </button>
                  </>
                )}
              </div>

              {voice.micBlocked && live && (
                <p className="mt-3 text-sm text-muted">
                  The microphone is blocked in this browser; type instead.
                </p>
              )}
              {voice.failed && (
                <p className="mt-3 text-sm text-bad">
                  The agent did not join the room. Its worker may be starting up or not running.
                </p>
              )}
              {voice.startError && (
                <p className="mt-3 text-sm text-bad">The call could not start. {voice.startError}</p>
              )}
              {call.error && live && (
                <p className="mt-3 rounded-lg bg-bad-soft px-3 py-2 text-left text-sm text-ink">
                  <span className="font-medium">{call.error.stage} error.</span> {call.error.hint}
                  {call.error.recoverable ? ' Retrying.' : ''}
                  {call.error.detail && (
                    <span className="mt-1 block font-mono text-xs break-words text-muted">
                      {call.error.detail}
                    </span>
                  )}
                </p>
              )}
            </section>

            {phase === 'ended' && call.summary && <SummaryCard summary={call.summary} />}

            <section className="rounded-xl border border-line bg-white p-4">
              <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">Try saying</h2>
              <div className="mt-2 flex flex-wrap gap-2">
                {TRY_SAYING.map((line) => (
                  <button
                    key={line}
                    onClick={() => voice.say(line)}
                    disabled={!live}
                    title={live ? 'Send this line as text' : 'Start a call first'}
                    className="rounded-full border border-line px-3 py-1.5 text-left text-sm text-ink hover:bg-paper disabled:opacity-60"
                  >
                    {line}
                  </button>
                ))}
              </div>
              <p className="mt-2 text-xs text-muted">
                Say these out loud, or click one during a call to send it as text.
              </p>
            </section>
          </div>

          <Conversation
            voice={voice}
            title="Conversation"
            emptyText="Start a call. Everything the customer page hides is shown around this transcript."
            className="min-h-[420px] lg:h-[calc(100vh-250px)] lg:min-h-[520px]"
          />

          <div className="space-y-4">
            <StatementShare voice={voice} />
            <Insights call={call} />
          </div>
        </div>
      </div>
    </SessionProvider>
  );
}
