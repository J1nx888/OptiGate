import { http, HttpResponse } from 'msw';

import type { SessionInfo } from '@/api/endpoints/auth';
import type { Meta } from '@/api/endpoints/meta';
import type { EntityLookups } from '@/api/endpoints/lookups';

/** Default handlers every test gets (a signed-in admin, empty lookups).
 *  Tests override with server.use(...). */
export const session: SessionInfo = {
  username: 'admin',
  csrf_token: 'test-csrf',
  expires_at: '2026-10-06T00:00:00Z',
  idle_timeout_seconds: 43200,
};

export const meta: Meta = {
  household_time_zone: 'America/New_York',
  pending_approval_count: 0,
  interception_down: false,
  health_problems: 0,
  health_warnings: 0,
  youtube_pending_requests: 0,
  integrations: { youtube: false, crunchyroll: false },
  admin_links: {
    youtube: {
      channel: 'https://www.youtube.com/channel/{id}',
      video: 'https://www.youtube.com/watch?v={id}',
    },
    crunchyroll: { show: 'https://www.crunchyroll.com/series/{id}' },
  },
};

const emptyLookups: EntityLookups = { users: [], groups: [], devices: [] };

export const handlers = [
  http.get('/api/v1/auth/session', () => HttpResponse.json(session)),
  http.get('/api/v1/meta', () => HttpResponse.json(meta)),
  http.get('/api/v1/lookups/entities', () => HttpResponse.json(emptyLookups)),
  http.get('/api/v1/lookups/time-zones', () =>
    HttpResponse.json({ items: ['UTC', 'America/New_York'] }),
  ),
  http.get('/api/v1/lookups/origin', () => HttpResponse.json(null)),
];
