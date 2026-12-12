import type { Metadata } from 'next';
import Link from 'next/link';
import ConsoleApp from '@/components/ConsoleApp';

export const metadata: Metadata = {
  title: 'Console · voice agent behind the scenes',
};

const REPO_URL = process.env.NEXT_PUBLIC_REPO_URL;

/** Not linked from the customer page. For whoever runs or reviews the agent. */
export default function ConsolePage() {
  return (
    <main className="mx-auto max-w-[1280px] px-4 py-5 lg:px-6 lg:py-7">
      <header className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-ink">
            Console <span className="font-normal text-muted">· the voice agent behind the scenes</span>
          </h1>
          <p className="text-sm text-muted">
            The same call a customer has, with each model, tool call, timing and error visible.
          </p>
        </div>
        <nav className="flex items-center gap-4 text-sm">
          <Link href="/" className="font-medium text-accent hover:underline">
            Customer page
          </Link>
          <Link href="/leads" className="font-medium text-accent hover:underline">
            Leads
          </Link>
          {REPO_URL && (
            <a href={REPO_URL} className="font-medium text-accent hover:underline">
              Code
            </a>
          )}
        </nav>
      </header>
      <ConsoleApp />
    </main>
  );
}
