/**
 * POST /api/token
 *
 * The browser cannot hold the LiveKit API secret, so it asks this route for a
 * short-lived token instead. The token lets one visitor join one new room, and
 * tells LiveKit to dispatch our voice agent into that room.
 *
 * Everything that matters is decided here, on the server: the room name, the
 * identity and which agent joins. Whatever the browser sends in the request
 * body is ignored, so a visitor cannot join someone else's call or summon a
 * different agent.
 */

import { NextRequest, NextResponse } from 'next/server';
import { AccessToken } from 'livekit-server-sdk';
import { RoomAgentDispatch, RoomConfiguration } from '@livekit/protocol';
import { allowToken } from '@/lib/ratelimit';

const AGENT_NAME = process.env.AGENT_NAME ?? 'card-advisor';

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
    agents: [new RoomAgentDispatch({ agentName: AGENT_NAME })],
    maxParticipants: 2, // the customer and the agent
    emptyTimeout: 30,
    departureTimeout: 10,
  });

  return NextResponse.json(
    { server_url: LIVEKIT_URL, participant_token: await token.toJwt() },
    { status: 201 },
  );
}
