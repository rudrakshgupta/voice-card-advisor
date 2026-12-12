/**
 * Per-visitor limit on room tokens, for a public demo link.
 *
 * The page asks for a token when it loads (LiveKit pre-warms the connection)
 * and again after each call, so this counts page loads and calls, not calls
 * alone. It exists to stop a script from minting tokens in a loop. The actual
 * spending limits live in the agent, where the money is spent: a daily call
 * budget and a hard time limit per call (see agent/agent.py).
 *
 * With Upstash Redis configured the counter is shared across server instances;
 * without it the counter lives in this instance's memory, which is best effort.
 */

const PER_IP = Number(process.env.MAX_TOKENS_PER_IP_PER_DAY ?? 60);
const DAY_SECONDS = 24 * 60 * 60;

const memory = new Map<string, number>();

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

async function redisIncr(key: string): Promise<number | null> {
  const url = process.env.UPSTASH_REDIS_REST_URL;
  const token = process.env.UPSTASH_REDIS_REST_TOKEN;
  if (!url || !token) return null;
  const res = await fetch(`${url.replace(/\/$/, '')}/pipeline`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify([
      ['INCR', key],
      ['EXPIRE', key, String(DAY_SECONDS)],
    ]),
    cache: 'no-store',
  });
  if (!res.ok) throw new Error(`rate-limit store answered ${res.status}`);
  const out = (await res.json()) as { result?: number }[];
  return Number(out[0]?.result ?? 0);
}

function memoryIncr(key: string): number {
  // Drop yesterday's keys so the map cannot grow without bound.
  for (const old of memory.keys()) if (!old.includes(today())) memory.delete(old);
  const n = (memory.get(key) ?? 0) + 1;
  memory.set(key, n);
  return n;
}

export async function allowToken(ip: string): Promise<{ ok: true } | { ok: false; reason: string }> {
  const key = `advisor:tokens:${today()}:${ip}`;
  let count: number;
  try {
    count = (await redisIncr(key)) ?? memoryIncr(key);
  } catch (err) {
    // If the counter store is down, let the visitor through: the agent still
    // enforces its own limits, and a broken demo is the worse outcome.
    console.error('rate limit check failed, allowing request:', err);
    return { ok: true };
  }
  if (count > PER_IP) {
    return { ok: false, reason: 'This demo has a daily limit per visitor. Please try again tomorrow.' };
  }
  return { ok: true };
}
