import { http, HttpResponse } from 'msw';

import type { Home } from '@/api/endpoints/home';
import type { ChildDevice, UserDetail } from '@/api/endpoints/users';
import { server } from '@/test/msw/server';
import { notPaused } from '@/pages/home/pauseFixtures';

export const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

/** A made-up child as their page has them, for the tests. */
export function detail(over: Partial<UserDetail> = {}): UserDetail {
  return {
    user: { id: 1, username: 'kid1', display_name: 'Alex' },
    now: {
      id: 1,
      name: 'Alex',
      pause: notPaused(0),
      schedules: [],
      phones_screen_time_off: [],
      phone_id: null,
      today: null,
      then: null,
      most_used: [],
    },
    active_schedules: [],
    schedules: [],
    schedule_gaps: [],
    active_override: null,
    override_schedules: [],
    safesearch: { choice: 'inherit', household_enabled: false },
    dns_pin_enforce: false,
    dns_pinning_checking: true,
    devices: [],
    shows: [],
    other_approved_shows: [],
    blocked_categories: [],
    youtube_live: null,
    youtube_search: null,
    holiday: null,
    ...over,
  };
}

export const childDevice = (over: Partial<ChildDevice> = {}): ChildDevice => ({
  id: 7,
  mac_address: 'aa:bb:cc:dd:ee:01',
  label: 'iPad',
  ignored: false,
  pause: null,
  pending: false,
  has_app: false,
  online: false,
  last_seen_at: null,
  battery_percent: null,
  ...over,
});

export const nothingWaits: Home = {
  children: [],
  apps: [],
  time_requests: [],
  site_requests: [],
  youtube_requests: [],
  folder_requests: {},
  new_devices: [],
  without_owner: [],
  household_paused_at: null,
};

/** A box with this child, and what waits on Home. */
export function serveChild(body: UserDetail, home: Partial<Home> = {}) {
  server.use(
    http.get('/api/v1/users/1', () => HttpResponse.json(body)),
    http.get('/api/v1/home', () => HttpResponse.json({ ...nothingWaits, ...home })),
    http.get('/api/v1/safety-alerts', () => HttpResponse.json({ alerts: [] })),
    http.get('/api/v1/settings/kids-alerts', () =>
      HttpResponse.json({
        enabled: true,
        text: 'title',
        people: [{ id: 1, name: 'Alex', on: true, devices_on: 1 }],
      }),
    ),
  );
}
