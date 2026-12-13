/**
 * POST /api/token
 *
 * The browser cannot hold the LiveKit API secret, so it asks this route for a
 * short-lived token instead. The token lets one visitor join one new room, and
 * tells LiveKit to dispatch our voice agent into that room.
 *
 * Everything that matters is decided here, on the server: the room name, the
 * identity and which agent joins. The only thing the browser gets a say in is
 * the language to open the call in, and that is accepted only if it matches one
 * of the eleven the agent speaks. Nothing else in the request body is read, so a
 * visitor cannot join someone else's call or summon a different agent.
 */

import { NextRequest, NextResponse } from 'next/server';
import { AccessToken } from 'livekit-server-sdk';
import { RoomAgentDispatch, RoomConfiguration } from '@livekit/protocol';
import { allowToken } from '@/lib/ratelimit';
import { LANGUAGE_LINES } from '@/lib/languages';

const AGENT_NAME = process.env.AGENT_NAME ?? 'card-advisor';

const SPOKEN = new Set(LANGUAGE_LINES.map((line) => line.code));

/**
 * The language the page asked to open the call in, or null.
 *
 * The browser sends it as a participant attribute, the shape the LiveKit token
 * endpoint already uses. It is matched against the languages the agent actually
 * speaks and passed on as the agent's dispatch metadata; anything else is dropped
 * rather than forwarded, so the agent never reads a value this route has not seen.
 */
async function askedLanguage(request: NextRequest): Promise<string | null> {
  try {
    const body = await request.json();
    const code = body?.participant_attributes?.language;
    return typeof code === 'string' && SPOKEN.has(code) ? code : null;
  } catch {
    return null; // no body, or not JSON: the call opens in English
  }
}

export async function POST(request: NextRequest) {
  const { LIVEKIT_API_KEY, LIVEKIT_API_SECRET, LIVEKIT_URL } = process.env;
  if (!LIVEKIT_API_KEY || !LIVEKIT_API_SECRET || !LIVEKIT_URL) {
    return NextResponse.json(
      {
        error:
          'The server is missing its LiveKit settings (LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET).',
      },
      { status: 500 },
    );
  }

  const ip = request.headers.get('x-forwarded-for')?.split(',')[0]?.trim() || 'unknown';
  const gate = await allowToken(ip);
  if (!gate.ok) {
    return NextResponse.json({ error: gate.reason }, { status: 429 });
  }

  const language = await askedLanguage(request);

  const id = crypto.randomUUID().slice(0, 8);
  const roomName = `call-${id}`;

  const token = new AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET, {
    identity: `customer-${id}`,
    name: 'Customer',
    ttl: '10m', // time allowed to join; the call length is capped by the agent
  });
  token.addGrant({
    roomJoin: true,
    room: roomName,
    canPublish: true,
    canSubscribe: true,
    canPublishData: true,
  });
  token.roomConfig = new RoomConfiguration({
    agents: [
      new RoomAgentDispatch({
        agentName: AGENT_NAME,
        metadata: language ? JSON.stringify({ language }) : '',
      }),
    ],
    maxParticipants: 2, // the customer and the agent
    emptyTimeout: 30,
    departureTimeout: 10,
  });

  return NextResponse.json(
    { server_url: LIVEKIT_URL, participant_token: await token.toJwt() },
    { status: 201 },
  );
}
