'use client';

import { RoomAudioRenderer, SessionProvider } from '@livekit/components-react';
import { BRAND, CARDS } from '@/lib/brand';
import { ClientOnly, Conversation, Orb } from './Shared';
import { StatementShare } from './StatementShare';
import { type VoiceCall, clock, useVoiceCall } from './useVoiceCall';

/**
 * What a customer sees: a landing section, then the call. Nothing technical is
 * shown here. The same call, with every model, tool call and timing visible,
 * is on the /console page.
 */
export default function CustomerApp() {
  return (
    <ClientOnly fallback={<Landing />}>
      <Live />
    </ClientOnly>
  );
}

function Live() {
  const voice = useVoiceCall();
  return (
    <SessionProvider session={voice.session}>
      <RoomAudioRenderer />
      {voice.phase === 'idle' ? (
        <Landing onStart={voice.start} failed={Boolean(voice.startError)} />
      ) : (
        <CallScreen voice={voice} />
      )}
    </SessionProvider>
  );
}

/* ------------------------------------------------------------------ before the call */

function Landing({ onStart, failed = false }: { onStart?: () => void; failed?: boolean }) {
  return (
    <section className="grid items-center gap-10 py-4 lg:grid-cols-[1.15fr_0.85fr] lg:py-10">
      <div>
        <p className="text-sm font-semibold uppercase tracking-wide text-accent">{BRAND.product}</p>
        <h1 className="mt-3 text-4xl leading-[1.1] font-semibold tracking-tight text-balance text-ink sm:text-5xl">
          {BRAND.headline}
        </h1>
        <p className="mt-4 max-w-xl text-lg leading-relaxed text-muted">
          {BRAND.intro} {BRAND.languages}
        </p>

        <div className="mt-7 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            onClick={onStart}
            disabled={!onStart}
            className="rounded-full bg-accent px-7 py-3.5 text-base font-semibold text-white hover:bg-accent-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Talk to {BRAND.advisor}
          </button>
          <span className="text-sm text-muted">About 3 minutes. No microphone? You can type instead.</span>
        </div>
        {failed && (
          <p role="alert" className="mt-4 text-sm text-bad">
            We could not connect your call just now. Please try again in a moment.
          </p>
        )}

        <ul className="mt-9 grid gap-5 text-sm sm:grid-cols-3">
          <li>
            <p className="font-semibold text-ink">One clear suggestion</p>
            <p className="mt-1 text-muted">Based on where you spend, not a list of every card.</p>
          </li>
          <li>
            <p className="font-semibold text-ink">Straight answers</p>
            <p className="mt-1 text-muted">Fees, rewards and eligibility, stated plainly.</p>
          </li>
          <li>
            <p className="font-semibold text-ink">Safe by design</p>
            <p className="mt-1 text-muted">{BRAND.advisor} never asks for your OTP, PIN or card number.</p>
          </li>
        </ul>
      </div>

      <aside className="rounded-2xl border border-line bg-white p-5">
        <h2 className="text-[13px] font-semibold uppercase tracking-wide text-muted">{BRAND.cardsHeading}</h2>
        <ul className="mt-1 divide-y divide-line">
          {CARDS.map((c) => (
            <li key={c.name} className="py-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="font-semibold text-ink">{c.name}</span>
                <span className="text-xs text-muted">{c.fee}</span>
              </div>
              <p className="text-sm text-muted">{c.line}</p>
            </li>
          ))}
        </ul>
      </aside>
    </section>
  );
}

/* ------------------------------------------------------------------ during and after the call */

function statusLine(voice: VoiceCall): { title: string; detail: string } {
  if (voice.phase === 'connecting' || voice.joining) {
    return { title: `Calling ${BRAND.advisor}…`, detail: 'Connecting you now. This can take a few seconds.' };
  }
  if (voice.phase === 'ending') return { title: 'Ending the call…', detail: clock(voice.seconds) };
  if (voice.phase === 'ended') {
    return { title: `Thanks for talking to ${BRAND.advisor}`, detail: `Call length ${clock(voice.seconds)}` };
  }
  if (voice.failed) {
    return {
      title: `We could not reach ${BRAND.advisor}`,
      detail: 'Please end the call and try again in a moment.',
    };
  }
  const doing =
    voice.agentState === 'speaking'
      ? 'is speaking'
      : voice.agentState === 'thinking'
        ? 'is thinking…'
        : 'is listening';
  return { title: `${BRAND.advisor} ${doing}`, detail: clock(voice.seconds) };
}

function CallScreen({ voice }: { voice: VoiceCall }) {
  const { call } = voice;
  const status = statusLine(voice);
  const ended = voice.phase === 'ended';
  const card = call.recommendation?.recommended_card;

  return (
    <section className="grid gap-5 py-2 lg:grid-cols-[360px_minmax(0,1fr)]">
      <div className="space-y-4">
        <div className="rounded-2xl border border-line bg-white p-6 text-center">
          <Orb
            size="lg"
            track={voice.agentTrack}
            speaking={voice.live && voice.agentState === 'speaking'}
            listening={voice.stage === 'stt'}
          />
          <p className="mt-4 text-lg font-semibold text-ink" aria-live="polite">
            {status.title}
          </p>
          <p className="text-sm tabular-nums text-muted">{status.detail}</p>

          <div className="mt-5 flex justify-center gap-2">
            {ended ? (
              <button
                onClick={voice.start}
                className="rounded-full bg-accent px-6 py-2.5 text-sm font-semibold text-white hover:bg-accent-strong"
              >
                Talk to {BRAND.advisor} again
              </button>
            ) : (
              <>
                <button
                  onClick={voice.toggleMic}
                  disabled={!voice.live || voice.micBlocked}
                  aria-pressed={!voice.micOn}
                  className="rounded-full border border-line px-4 py-2.5 text-sm font-medium text-ink hover:bg-paper disabled:opacity-50"
                >
                  {voice.micBlocked ? 'Microphone off' : voice.micOn ? 'Mute' : 'Unmute'}
                </button>
                <button
                  onClick={voice.end}
                  disabled={!voice.live}
                  className="rounded-full bg-bad px-5 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
                >
                  End call
                </button>
              </>
            )}
          </div>

          {voice.micBlocked && voice.live && (
            <p className="mt-4 text-sm text-muted">
              Your browser is not sharing a microphone, so type your side of the conversation.
            </p>
          )}
          {call.error && voice.live && !voice.failed && (
            <p className="mt-4 text-sm text-muted">
              {BRAND.advisor} is having a little trouble on the line. Please bear with us.
            </p>
          )}
        </div>

        {call.lead && (
          <Notice title="Your application has started">
            We have sent a secure link by SMS to {call.lead.phone_masked} to complete the form and video KYC.
            {call.lead.card ? ` Card: ${call.lead.card}.` : ''}
          </Notice>
        )}
        {call.callback && (
          <Notice title="Your callback is booked">
            {call.callback.slot}. An advisor will call {call.callback.phone_masked}.
          </Notice>
        )}
        {call.doNotCall && (
          <Notice title="You will not be contacted again">We have noted your request.</Notice>
        )}

        <StatementShare voice={voice} />

        {card && (
          <div className="rounded-2xl border border-line bg-white p-4">
            <p className="text-[13px] font-semibold uppercase tracking-wide text-muted">Suggested for you</p>
            <div
              className="mt-3 flex aspect-[1.7/1] w-full flex-col justify-between rounded-xl p-4 text-white"
              style={{
                background: 'linear-gradient(135deg, var(--color-ink) 20%, var(--color-accent) 130%)',
              }}
            >
              <span className="text-sm text-white/75">{BRAND.cardLabel}</span>
              <div>
                <p className="text-xl font-semibold">{card.name}</p>
                <p className="text-sm text-white/75">{card.tagline}</p>
              </div>
            </div>
            <ul className="mt-3 space-y-1.5 text-sm text-ink">
              {(call.recommendation?.why_it_fits ?? []).map((point) => (
                <li key={point} className="flex gap-2">
                  <span aria-hidden className="mt-[7px] size-1.5 shrink-0 rounded-full bg-accent" />
                  <span>{point}</span>
                </li>
              ))}
            </ul>
            {call.recommendation?.fees && (
              <p className="mt-2 text-sm text-muted">{call.recommendation.fees}</p>
            )}
            <p className="mt-2 text-xs text-muted">Indicative only. Approval is subject to verification.</p>
          </div>
        )}
      </div>

      <div className="flex min-w-0 flex-col gap-4">
        <Conversation
          voice={voice}
          title="Your conversation"
          emptyText={`${BRAND.advisor} will greet you in a moment. Just speak naturally, and interrupt her whenever you like.`}
          className="min-h-[380px] lg:h-[calc(100vh-300px)] lg:min-h-[460px]"
        />
        {!ended && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm text-muted">You can ask:</span>
            {BRAND.youCanAsk.map((line) => (
              <button
                key={line}
                onClick={() => voice.say(line)}
                disabled={!voice.live}
                className="rounded-full border border-line bg-white px-3 py-1.5 text-sm text-ink hover:bg-paper disabled:opacity-60"
              >
                {line}
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

function Notice({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-good/30 bg-good-soft px-4 py-3">
      <p className="font-semibold text-ink">{title}</p>
      <p className="mt-0.5 text-sm text-muted">{children}</p>
    </div>
  );
}
