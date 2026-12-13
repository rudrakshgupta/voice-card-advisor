import Link from 'next/link';
import CustomerApp from '@/components/CustomerApp';
import { BRAND } from '@/lib/brand';

export default function Home() {
  return (
    <div className="flex min-h-screen flex-col">
      {/* When a real bank is named, this notice sits above everything and never scrolls out of the page flow. */}
      {BRAND.banner && (
        <p role="note" className="bg-ink px-4 py-2 text-center text-[13px] leading-snug text-white/90">
          {BRAND.banner}
        </p>
      )}

      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-[1180px] flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3.5 lg:px-6">
          <div className="flex items-center gap-2.5">
            <Mark />
            <span className="leading-tight">
              <span className="block text-lg font-semibold tracking-tight text-ink">{BRAND.wordmark}</span>
              <span className="block text-[11px] font-medium tracking-wide text-muted uppercase">
                {BRAND.wordmarkNote}
              </span>
            </span>
          </div>
          <span className="rounded-full border border-line px-3 py-1 text-xs text-muted">{BRAND.pill}</span>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1180px] flex-1 px-4 py-5 lg:px-6">
        <CustomerApp />
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-[1180px] flex-wrap items-start justify-between gap-x-10 gap-y-3 px-4 py-5 text-xs text-muted lg:px-6">
          <p className="max-w-3xl leading-relaxed">{BRAND.disclaimer}</p>
          <Link href="/console" className="shrink-0 font-medium text-accent hover:underline">
            See a call from the inside
          </Link>
        </div>
      </footer>
    </div>
  );
}

/** The demo's own mark, a sound wave. Deliberately not any bank's logo. */
function Mark() {
  return (
    <svg viewBox="0 0 32 32" className="size-9 shrink-0" aria-hidden>
      <rect width="32" height="32" rx="8" fill="var(--color-accent)" />
      <path
        d="M5 18c3.5 0 3.5-5 7-5s3.5 5 7 5 3.5-5 7-5"
        fill="none"
        stroke="white"
        strokeWidth="2.4"
        strokeLinecap="round"
      />
    </svg>
  );
}
