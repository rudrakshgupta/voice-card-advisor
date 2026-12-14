'use client';

import { useEffect, useRef, useState } from 'react';
import { RoomAudioRenderer, SessionProvider } from '@livekit/components-react';
import { BRAND, CARDS, THINGS_TO_SAY } from '@/lib/brand';
import { ENGLISH, LANGUAGE_LINES, type LanguageLine, clipFor } from '@/lib/languages';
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
        <Landing
          onStart={voice.start}
          failed={Boolean(voice.startError)}
          onLanguage={voice.changeLanguage}
        />
      ) : (
        <CallScreen voice={voice} />
      )}
    </SessionProvider>
  );
}

/* ------------------------------------------------------------------ before the call */

function Landing({
  onStart,
  failed = false,
  onLanguage,
}: {
  onStart?: () => void;
  failed?: boolean;
  /** Told the code of the language the call should open in. */
  onLanguage?: (code: string) => void;
}) {
  const [picked, setPicked] = useState<LanguageLine>(ENGLISH);
  return (
    <div className="pb-8">
      <section className="grid items-center gap-x-12 gap-y-10 pt-6 lg:grid-cols-[1.15fr_0.85fr] lg:pt-12">
        <div>
          <RetypingHeadline />

          <div className="mt-4">
            <p className="font-semibold text-ink">Ask {BRAND.advisor} about</p>
            <ul className="mt-3 max-w-xl space-y-2">
              {BRAND.asks.map((ask) => (
                <li key={ask} className="flex gap-2.5 text-[15px] leading-relaxed text-muted">
                  <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-highlight" />
                  {ask}
                </li>
              ))}
            </ul>
          </div>

          <LanguageStrip
            picked={picked}
            onPick={(line) => {
              setPicked(line);
              onLanguage?.(line.code);
            }}
          />

          {/* Below the strip, because which language it opens in is what the strip just decided. */}
          <div className="mt-6 flex w-fit flex-col items-center">
            <button
              onClick={onStart}
              disabled={!onStart}
              className="inline-flex items-center gap-2.5 rounded-full bg-accent px-7 py-3.5 text-base font-semibold text-white shadow-[0_10px_24px_-12px_rgba(0,76,143,0.85)] hover:bg-accent-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
            >
              <MicIcon />
              <span>
                Talk to {BRAND.advisor}
                {picked.code !== ENGLISH.code && (
                  <span lang={picked.tag} className="ml-2 font-normal text-white/75">
                    · {picked.native}
                  </span>
                )}
              </span>
            </button>
            <span className="mt-2 text-xs italic text-muted">For free</span>
          </div>
          {failed && (
            <p role="alert" className="mt-4 text-sm text-bad">
              We could not connect your call just now. Please try again in a moment.
            </p>
          )}
        </div>

        <Preview />
      </section>

      <section className="mt-16">
        <h2 className="text-2xl font-semibold tracking-tight text-ink">There is no script. Say it your way.</h2>
        <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {THINGS_TO_SAY.map((group, i) => (
            <li key={group.title} className="rounded-2xl border border-line bg-white p-5">
              <p className="text-xs font-semibold tabular-nums text-accent">0{i + 1}</p>
              <p className="mt-1 font-semibold text-ink">{group.title}</p>
              <p className="mt-1 text-sm text-muted">{group.note}</p>
              <ul className="mt-4 space-y-1.5">
                {group.lines.map((line) => (
                  <li key={line} className="rounded-lg bg-paper px-3 py-2 text-sm text-ink">
                    {line}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-16">
        <h2 className="text-2xl font-semibold tracking-tight text-ink">{BRAND.cardsHeading}</h2>
        <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {CARDS.map((card) => (
            <li key={card.name} className="flex flex-col rounded-2xl border border-line bg-white p-5">
              <CardArt />
              <p className="mt-4 font-semibold text-ink">{card.name}</p>
              <p className="mt-1 flex-1 text-sm text-muted">{card.line}</p>
              <p className="mt-4 self-start rounded-full bg-accent-soft px-2.5 py-1 text-xs font-medium text-accent-strong">
                {card.fee}
              </p>
            </li>
          ))}
        </ul>
      </section>

      <section className="mt-16 grid gap-4 rounded-3xl bg-ink px-6 py-7 sm:grid-cols-3">
        {ASSURANCES.map((item) => (
          <Assurance key={item.title} {...item} />
        ))}
      </section>
    </div>
  );
}


/** What the page claims, and what is actually behind each claim. */
const ASSURANCES: { title: string; behind: string; icon: 'card' | 'language' | 'shield' }[] = [
  {
    title: 'One card that fits',
    behind: `Chosen by the bank's rules from what you tell ${BRAND.advisor}. The fee is stated up front, and approval is never promised.`,
    icon: 'card',
  },
  {
    title: 'Speaks your language',
    behind: 'English, Hindi and nine more Indian languages. Start anywhere, and switch by voice or with one tap.',
    icon: 'language',
  },
  {
    title: 'Safe, and your call',
    behind: 'Never asks for your OTP, PIN, card number, PAN or Aadhaar. Apply now, or have a person call you back.',
    icon: 'shield',
  },
];

const ASSURANCE_ICON = {
  card: 'M3 7.5h18M3 6.2A2.2 2.2 0 0 1 5.2 4h13.6A2.2 2.2 0 0 1 21 6.2v11.6A2.2 2.2 0 0 1 18.8 20H5.2A2.2 2.2 0 0 1 3 17.8z',
  language: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM3.5 9h17M3.5 15h17M12 3a16 16 0 0 1 0 18M12 3a16 16 0 0 0 0 18',
  shield: 'M12 3.5 5 6.2v5.4c0 4 2.9 7.4 7 8.9 4.1-1.5 7-4.9 7-8.9V6.2z',
};

/**
 * A claim with the mechanism folded behind it: the heading and mark are always
 * there, and the sentence that says what is really happening opens on hover, or
 * on focus so a keyboard or a touch screen can reach it too. The 0fr-to-1fr grid
 * row is what lets a hidden element animate to its own height.
 */
function Assurance({ title, behind, icon }: (typeof ASSURANCES)[number]) {
  return (
    <button
      type="button"
      className="group rounded-2xl px-4 py-4 text-left text-white transition-colors hover:bg-white/5 focus-visible:bg-white/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white/40"
    >
      <span className="flex items-center gap-2.5">
        <svg
          viewBox="0 0 24 24"
          className="size-5 shrink-0 text-highlight transition-transform duration-300 group-hover:scale-110"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden
        >
          <path d={ASSURANCE_ICON[icon]} />
        </svg>
        <span className="font-semibold">{title}</span>
        <svg
          viewBox="0 0 24 24"
          className="ml-auto size-4 shrink-0 text-white/35 transition-transform duration-300 group-hover:rotate-90 group-focus-visible:rotate-90"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          aria-hidden
        >
          <path d="M9 5l7 7-7 7" />
        </svg>
      </span>
      <span className="grid grid-rows-[0fr] transition-all duration-300 group-hover:grid-rows-[1fr] group-focus-visible:grid-rows-[1fr]">
        <span className="overflow-hidden">
          <span className="block pt-2 text-sm leading-relaxed text-white/70">{behind}</span>
        </span>
      </span>
    </button>
  );
}


/**
 * A drawn stand-in for the card, in the demo's own colours. The bank's card artwork is
 * not used: on the HDFC concept it would make the page look like the bank's own.
 */
function CardArt() {
  return (
    <span
      aria-hidden
      className="relative flex h-[72px] w-[114px] shrink-0 flex-col justify-between self-start overflow-hidden rounded-lg bg-gradient-to-br from-accent to-accent-strong p-2.5"
    >
      <span className="absolute -right-5 -bottom-6 size-16 rounded-full bg-white/10" />
      <span className="h-3.5 w-5 rounded-[3px] bg-amber-200/80" />
      <span className="flex items-end gap-1">
        <span className="h-1 w-6 rounded-full bg-white/50" />
        <span className="h-1 w-3 rounded-full bg-white/30" />
      </span>
    </span>
  );
}

/** True when the visitor has asked their system for less animation. */
function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    const read = () => setReduced(query.matches);
    read();
    query.addEventListener('change', read);
    return () => query.removeEventListener('change', read);
  }, []);
  return reduced;
}

function Caret({ blink = false }: { blink?: boolean }) {
  return (
    <span
      aria-hidden
      className={`ml-1 inline-block h-[0.78em] w-[3px] translate-y-[0.06em] bg-highlight align-middle ${
        blink ? 'animate-pulse' : ''
      }`}
    />
  );
}

/**
 * Every translation is laid in the same grid cell, so the heading is as tall as
 * its tallest line and nothing below it moves. That only works if the eleven
 * lines are about the same height. The Indic scripts set noticeably wider and
 * taller than Geist at the same size, so they are given a smaller one, and the
 * line height is set here rather than inherited (see the :lang rule in
 * globals.css). The sentences themselves are kept to a similar length.
 */
const HEADLINE_SIZE: Record<string, string> = {
  en: 'text-[1.8rem] sm:text-[2.4rem]',
  // Malayalam sets the widest of the eleven; at the shared size its sentence runs to three lines.
  ml: 'text-[1.35rem] sm:text-[1.7rem]',
};
const HEADLINE_SIZE_INDIC = 'text-[1.6rem] sm:text-[2.15rem]';

function headlineType(line: LanguageLine): string {
  return `[grid-area:1/1] leading-[1.16] ${HEADLINE_SIZE[line.code] ?? HEADLINE_SIZE_INDIC}`;
}

/**
 * The headline types itself out, erases itself and types the next language,
 * round all eleven. Every translation is also rendered invisibly in the same
 * grid cell, so the heading already stands as tall as its tallest line and
 * nothing below it moves while the typing runs. Screen readers get the English
 * sentence once, from the heading's label, and none of the animation.
 */
function RetypingHeadline() {
  const reduced = usePrefersReducedMotion();
  const [index, setIndex] = useState(0);
  const [typed, setTyped] = useState(ENGLISH.headline.length);
  const [erasing, setErasing] = useState(false);
  const line = LANGUAGE_LINES[index];

  useEffect(() => {
    if (reduced) return;
    let timer: ReturnType<typeof setTimeout>;
    if (!erasing && typed < line.headline.length) timer = setTimeout(() => setTyped(typed + 1), 45);
    else if (!erasing) timer = setTimeout(() => setErasing(true), 2200);
    else if (typed > 0) timer = setTimeout(() => setTyped(typed - 1), 20);
    // Erased: a short beat on the empty line, then start the next language.
    else
      timer = setTimeout(() => {
        setErasing(false);
        setIndex((at) => (at + 1) % LANGUAGE_LINES.length);
      }, 260);
    return () => clearTimeout(timer);
  }, [reduced, erasing, typed, line]);

  // Less motion asked for: whole sentences, one every few seconds, no typing.
  useEffect(() => {
    if (!reduced) return;
    const timer = setInterval(() => setIndex((at) => (at + 1) % LANGUAGE_LINES.length), 4000);
    return () => clearInterval(timer);
  }, [reduced]);

  return (
    <h1 aria-label={ENGLISH.headline} className="grid font-semibold tracking-tight text-ink">
      {LANGUAGE_LINES.map((other) => (
        <span key={other.code} aria-hidden lang={other.tag} className={`invisible ${headlineType(other)}`}>
          {other.headline}
          <Caret />
        </span>
      ))}
      <span aria-hidden lang={line.tag} className={headlineType(line)}>
        {reduced ? line.headline : line.headline.slice(0, typed)}
        <Caret blink />
      </span>
    </h1>
  );
}

function SpeakerIcon({ playing }: { playing: boolean }) {
  return (
    <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="M4 9.5h3.6L12 5.6v12.8L7.6 14.5H4z" strokeLinejoin="round" />
      <path d="M15.8 9.3a3.8 3.8 0 0 1 0 5.4" strokeLinecap="round" />
      <path
        d="M18.6 6.5a7.8 7.8 0 0 1 0 11"
        strokeLinecap="round"
        className={playing ? 'animate-pulse' : 'opacity-35'}
      />
    </svg>
  );
}

/**
 * One sentence, in whichever of the eleven languages the visitor picks, spoken
 * by the same Sarvam voice that answers a call in that language. The clips are
 * made once by agent/make_language_clips.py and served from web/public/voices,
 * so the page costs no API call and plays with no wait. If a clip is missing
 * the sentence still changes; only the sound is lost.
 */
function LanguageStrip({ picked, onPick }: { picked: LanguageLine; onPick: (line: LanguageLine) => void }) {
  const [playing, setPlaying] = useState(false);
  const player = useRef<HTMLAudioElement | null>(null);

  useEffect(() => () => player.current?.pause(), []);

  function say(line: LanguageLine) {
    const audio = (player.current ??= new Audio());
    audio.pause();
    audio.src = clipFor(line.code);
    audio.onended = () => setPlaying(false);
    audio.onerror = () => setPlaying(false);
    audio
      .play()
      .then(() => setPlaying(true))
      .catch(() => setPlaying(false));
  }

  return (
    <div className="mt-9 max-w-xl rounded-2xl border border-line bg-white p-5">
      <p lang={picked.tag} className="text-xs font-semibold uppercase tracking-wide text-muted">
        {picked.pick}
      </p>
      <div className="mt-3 flex items-center gap-3">
        <button
          type="button"
          onClick={() => say(picked)}
          aria-label={`Hear it in ${picked.name}`}
          className="grid size-10 shrink-0 place-items-center rounded-full bg-accent-soft text-accent transition-colors hover:bg-accent hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <SpeakerIcon playing={playing} />
        </button>
        <p lang={picked.tag} className="text-lg font-medium text-ink">
          {picked.say}
        </p>
      </div>
      <ul className="mt-4 flex flex-wrap gap-1.5">
        {LANGUAGE_LINES.map((line) => {
          const chosen = line.code === picked.code;
          return (
            <li key={line.code}>
              <button
                type="button"
                lang={line.tag}
                aria-pressed={chosen}
                onClick={() => {
                  onPick(line);
                  say(line);
                }}
                className={`rounded-full border px-3 py-1 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${
                  chosen
                    ? 'border-accent bg-accent text-white'
                    : 'border-line bg-white text-ink hover:border-accent hover:text-accent'
                }`}
              >
                {line.native}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function MicIcon({ small = false }: { small?: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={small ? 'size-4' : 'size-5'}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" strokeLinecap="round" />
    </svg>
  );
}

/** A short made-up exchange, so a visitor sees what a call is like before starting one. */
function Preview() {
  return (
    <aside aria-label="Example conversation" className="relative">
      <div aria-hidden className="absolute -inset-4 -z-10 rounded-[2.5rem] bg-accent-soft" />
      <div className="rounded-3xl border border-line bg-white p-5 shadow-[0_24px_60px_-36px_rgba(27,26,23,0.55)]">
        <div className="flex items-center gap-3 border-b border-line pb-4">
          <span className="grid size-10 shrink-0 place-items-center rounded-full bg-accent text-white">
            <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden>
              <path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2" strokeLinecap="round" />
            </svg>
          </span>
          <div className="min-w-0">
            <p className="font-semibold text-ink">{BRAND.advisor}</p>
            <p className="text-xs text-muted">AI card advisor</p>
          </div>
          <span className="ml-auto rounded-full border border-line px-2.5 py-1 text-xs text-muted">Sample</span>
        </div>
        <ol className="mt-4 space-y-3">
          {BRAND.preview.map((message, i) => (
            <li key={i} className={message.who === 'you' ? 'flex justify-end' : 'flex'}>
              <p
                className={`max-w-[86%] rounded-2xl px-4 py-2.5 text-[15px] leading-relaxed ${
                  message.who === 'you' ? 'bg-ink text-white' : 'bg-paper text-ink'
                }`}
              >
                {message.text}
              </p>
            </li>
          ))}
        </ol>
      </div>
    </aside>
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

/**
 * A button that switches the language mid-call.
 *
 * Someone who cannot follow what is being spoken cannot ask for another language
 * out loud, which is the whole point of having it here: the names are written in
 * their own scripts, so it can be used without reading a word of English.
 */
function LanguageButton({ voice }: { voice: VoiceCall }) {
  const [open, setOpen] = useState(false);
  // What the agent is actually answering in, which the customer can also change
  // simply by speaking another language; the page's own choice until it reports one.
  const speaking = voice.call.replyLanguage?.code ?? voice.language;
  const now = LANGUAGE_LINES.find((line) => line.code === speaking) ?? ENGLISH;

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((was) => !was)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Change language"
        className="flex items-center gap-1.5 rounded-full bg-ink/[0.06] py-2 pr-2 pl-3 text-sm font-medium text-ink transition-colors hover:bg-ink/[0.11] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        <GlobeIcon />
        <span lang={now.tag}>{now.native}</span>
        <ChevronUpDownIcon />
      </button>
      {open && (
        <>
          <button
            type="button"
            aria-hidden
            tabIndex={-1}
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-10 cursor-default"
          />
          <ul
            role="menu"
            className="absolute right-0 z-20 mt-2 max-h-[min(24rem,60vh)] w-60 overflow-y-auto rounded-xl border border-ink/10 bg-white/85 p-1 shadow-[0_18px_50px_-12px_rgba(12,26,43,0.35)] backdrop-blur-xl"
          >
            {LANGUAGE_LINES.map((line) => {
              const chosen = line.code === now.code;
              return (
                <li key={line.code} role="none">
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={chosen}
                    onClick={() => {
                      void voice.changeLanguage(line.code);
                      setOpen(false);
                    }}
                    className="group flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[15px] text-ink hover:bg-accent hover:text-white"
                  >
                    <TickIcon faint={!chosen} />
                    <span lang={line.tag}>{line.native}</span>
                    <span className="ml-auto text-xs text-muted group-hover:text-white/70">{line.name}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}

/** The two half-chevrons Apple puts on a pop-up button, to say it opens a menu. */
function ChevronUpDownIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      className="size-4 text-muted"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="M5 6.5 8 3.5l3 3M5 9.5l3 3 3-3" />
    </svg>
  );
}

function TickIcon({ faint }: { faint: boolean }) {
  return (
    <svg
      viewBox="0 0 16 16"
      className={`size-3.5 shrink-0 ${faint ? 'invisible' : ''}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      <path d="m3 8.5 3.2 3.2L13 5" />
    </svg>
  );
}

/** A microphone with a line through it, for the muted state. */
function MicOffIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="M9 9V6a3 3 0 0 1 5.9-.8M15 11.5V12a3 3 0 0 1-4.3 2.7" strokeLinecap="round" />
      <path d="M5 11a7 7 0 0 0 10.3 6.2M19 11a7 7 0 0 1-.6 2.8M12 18v3" strokeLinecap="round" />
      <path d="M3.5 3.5 20.5 20.5" strokeLinecap="round" />
    </svg>
  );
}

/** Apple's hang-up glyph: the handset, tipped over. */
function EndCallIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-4" aria-hidden>
      <g transform="rotate(135 12 12)">
        <path
          d="M22 16.92v3a2 2 0 0 1-2.18 2 19.8 19.8 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.12 4.2 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"
          fill="currentColor"
        />
      </g>
    </svg>
  );
}

function GlobeIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <circle cx="12" cy="12" r="9" />
      <path d="M3.5 9h17M3.5 15h17M12 3a16 16 0 0 1 0 18M12 3a16 16 0 0 0 0 18" />
    </svg>
  );
}

/**
 * The call. The conversation is the middle of the screen and keeps one height
 * from the first word to the last, so nothing shifts under the reader while the
 * agent is talking: the status bar above it is a fixed height, the level meter
 * sits inside the conversation's own bottom-right corner, and everything the
 * call produces along the way (an application, a callback, the suggested card)
 * goes in a column beside it rather than above it.
 */
function CallScreen({ voice }: { voice: VoiceCall }) {
  const { call } = voice;
  const status = statusLine(voice);
  const ended = voice.phase === 'ended';
  const card = call.recommendation?.recommended_card;

  return (
    <section className="py-2 lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:items-start lg:gap-5">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-3">
        <div className="flex min-h-[46px] flex-wrap items-center gap-x-3 gap-y-2">
          {/* On a phone the status takes its own line: sharing one with three buttons cut it to "Sa…". */}
          <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
            <p className="truncate text-base font-semibold text-ink" aria-live="polite">
              {status.title}
            </p>
            <p className="truncate text-xs tabular-nums text-muted">{status.detail}</p>
          </div>

          {ended ? (
            <button
              onClick={voice.start}
              className="rounded-full bg-accent px-5 py-2.5 text-sm font-semibold text-white hover:bg-accent-strong"
            >
              Talk to {BRAND.advisor} again
            </button>
          ) : (
            <>
              <LanguageButton voice={voice} />
              <button
                onClick={voice.toggleMic}
                disabled={!voice.live || voice.micBlocked}
                aria-pressed={!voice.micOn}
                className="flex items-center gap-1.5 rounded-full bg-ink/[0.06] px-3.5 py-2 text-sm font-medium text-ink transition-colors hover:bg-ink/[0.11] disabled:opacity-50"
              >
                {voice.micOn && !voice.micBlocked ? <MicIcon small /> : <MicOffIcon />}
                {voice.micBlocked ? 'Microphone off' : voice.micOn ? 'Mute' : 'Unmute'}
              </button>
              <button
                onClick={voice.end}
                disabled={!voice.live}
                className="flex items-center gap-1.5 rounded-full bg-bad px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
              >
                <EndCallIcon />
                End call
              </button>
            </>
          )}
        </div>

        <Conversation
          voice={voice}
          title="Your conversation"
          emptyText={`${BRAND.advisor} will greet you in a moment. Just speak naturally, and interrupt her whenever you like.`}
          className="h-[clamp(26rem,62vh,40rem)]"
          corner={
            <Orb
              size="sm"
              track={voice.agentTrack}
              speaking={voice.live && voice.agentState === 'speaking'}
              listening={voice.stage === 'stt'}
            />
          }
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

        {voice.micBlocked && voice.live && (
          <p className="text-sm text-muted">
            Your browser is not sharing a microphone, so type your side of the conversation.
          </p>
        )}
        {call.error && voice.live && !voice.failed && (
          <p className="text-sm text-muted">
            {BRAND.advisor} is having a little trouble on the line. Please bear with us.
          </p>
        )}
      </div>

      <aside className="mt-5 space-y-4 lg:mt-0">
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
            {call.recommendation?.fees && <p className="mt-2 text-sm text-muted">{call.recommendation.fees}</p>}
            <p className="mt-2 text-xs text-muted">Indicative only. Approval is subject to verification.</p>
          </div>
        )}
      </aside>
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
