import { http, HttpResponse } from 'msw';

import type { AdminPhonesView } from '@/api/endpoints/adminPhones';
import type { BlockedServicesResponse } from '@/api/endpoints/blockedServices';
import type { SessionInfo } from '@/api/endpoints/auth';
import type { DnsVersionsView } from '@/api/endpoints/dnsVersions';
import type { Meta } from '@/api/endpoints/meta';
import type { UpdatesView } from '@/api/endpoints/updates';
import type { EntityLookups } from '@/api/endpoints/lookups';

/** Default handlers every test gets (a signed-in admin, empty lookups).
 *  Tests override with server.use(...). */
export const session: SessionInfo = {
  username: 'admin',
  csrf_token: 'test-csrf',
  expires_at: '2026-10-06T00:00:00Z',
  idle_timeout_seconds: 43200,
  remote: false,
  admin_phone: null,
};

/** A box installed from a release, with no newer one known (internal #749). */
export const noUpdates: UpdatesView = {
  enabled: true,
  service_installed: true,
  can_ask: true,
  installed: {
    version: '2.0.0',
    commit: 'c'.repeat(40),
    repository: 'https://github.com/J1nx888/OptiGate.git',
  },
  latest: null,
  update_available: false,
  checked_at: null,
  check_error: null,
  job: null,
  busy: false,
  go_back: null,
};

export const meta: Meta = {
  household_time_zone: 'America/New_York',
  pending_approval_count: 0,
  interception_down: false,
  interception_off: null,
  away_not_seen: [],
  checkins_stopped: [],
  needs_parent: 0,
  update_available: null,
  safety_alerts: [],
  safety_findings: [],
  remote: false,
  health_problems: 0,
  health_warnings: 0,
  youtube_pending_requests: 0,
  integration_requests: {},
  integrations: { 'away-from-home': false, youtube: false, crunchyroll: false },
  admin_links: {
    youtube: {
      channel: 'https://www.youtube.com/channel/{id}',
      video: 'https://www.youtube.com/watch?v={id}',
    },
    crunchyroll: { show: 'https://www.crunchyroll.com/series/{id}' },
  },
};

const emptyLookups: EntityLookups = { users: [], groups: [], devices: [] };
const noVersions: DnsVersionsView = {
  bundled_version: '15.6.0',
  running: null,
  selected: null,
  previous: null,
  versions: [],
  checked_at: null,
  check_error: null,
  check_requested_at: null,
  job: null,
  busy: false,
  last_switch: null,
  controller_up: false,
};

export const adminPhonesOff: AdminPhonesView = {
  enabled: false,
  ready: { away_on: false, endpoint_set: false, alerts_set: false, dashboard_reachable: false },
  address: null,
  phones: [],
};

/** The Services card on the Categories page, before the list is downloaded. */
export const noBlockedServices: BlockedServicesResponse = {
  catalog: {
    source: 'https://adguardteam.github.io/HostlistsRegistry/assets/services.json',
    updated_at: null,
    error: null,
  },
  update_requested_at: null,
  items: [],
};

export const handlers = [
  http.get('/api/v1/auth/session', () => HttpResponse.json(session)),
  http.get('/api/v1/meta', () => HttpResponse.json(meta)),
  http.get('/api/v1/devices/:id/managed/safety/alerts', () => HttpResponse.json({ alerts: [] })),
  // The Admin phones card on Integrations > Away from home (internal #247).
  http.get('/api/v1/admin-phones', () => HttpResponse.json(adminPhonesOff)),
  http.get('/api/v1/lookups/entities', () => HttpResponse.json(emptyLookups)),
  http.get('/api/v1/holidays', () =>
    HttpResponse.json({ items: [], today: '2026-10-13', max_days: 366 }),
  ),
  http.get('/api/v1/lookups/time-zones', () =>
    HttpResponse.json({ items: ['UTC', 'America/New_York'] }),
  ),
  http.get('/api/v1/lookups/origin', () => HttpResponse.json(null)),
  http.get('/api/v1/dns/versions', () => HttpResponse.json(noVersions)),
  http.get('/api/v1/updates', () => HttpResponse.json(noUpdates)),
  http.get('/api/v1/blocked-services', () => HttpResponse.json(noBlockedServices)),
  http.get('/api/v1/settings/kids-alerts', () =>
    HttpResponse.json({ enabled: false, text: 'title', people: [] }),
  ),
  // Messages to phones (internal #532): none sent, no phone to reach.
  http.get('/api/v1/managed/messages', () => HttpResponse.json({ messages: [], phones: 0 })),
  http.get('/api/v1/users/:id/messages', () => HttpResponse.json({ messages: [], phones: 0 })),
  http.get('/api/v1/devices/:id/managed/messages', () => HttpResponse.json({ messages: [] })),
];
