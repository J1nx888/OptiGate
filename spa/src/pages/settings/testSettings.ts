import { http, HttpResponse } from 'msw';

import type { SettingsView } from '@/api/endpoints/settings';
import { server } from '@/test/msw/server';

export const QUAD9 = 'https://dns10.quad9.net/dns-query (9.9.9.10)';
export const QUAD9_SECOND = 'https://dns10.quad9.net/dns-query (149.112.112.10)';
export const CLOUDFLARE = [
  'https://cloudflare-dns.com/dns-query (1.1.1.1)',
  'https://cloudflare-dns.com/dns-query (1.0.0.1)',
];
const GOOGLE = ['https://dns.google/dns-query (8.8.8.8)', 'https://dns.google/dns-query (8.8.4.4)'];

export const notice = (code: string, text: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' }, ...extra });

export const settings = (over: Partial<SettingsView> = {}): SettingsView => ({
  security: {
    admin_username: 'admin',
    ca_cert: {
      subject: 'O=OptiGate, CN=OptiGate CA',
      expires: 'Sep  1 00:00:00 2036 GMT',
      fingerprint: 'AB:CD',
    },
  },
  catalog: { show_region_specific_categories: false, last_synced_at: null },
  filtering: {
    safesearch_enabled: false,
    safesearch_engines: [
      { id: 'google', label: 'Google', enabled: true },
      { id: 'bing', label: 'Bing', enabled: false },
    ],
    safesearch_exceptions: [],
    block_page_mode: 'terminate',
  },
  resolver: {
    mode: 'forward',
    forwarders: [QUAD9],
    protocol: 'Https',
    dnssec_validation: true,
    preset: 'quad9',
    presets: [
      { id: 'quad9', forwarders: [QUAD9, QUAD9_SECOND], protocol: 'Https' },
      { id: 'cloudflare', forwarders: CLOUDFLARE, protocol: 'Https' },
      { id: 'google', forwarders: GOOGLE, protocol: 'Https' },
    ],
    backup: ['cloudflare', 'google'],
  },
  protections: { aaaa_filter: true, rebinding: true, rebinding_allowed: [] },
  network: {
    local_network: '192.168.1.0/24',
    network_sweep_enabled: true,
    network_sweep_interval_minutes: 60,
    arp_stall_detector_enabled: true,
    snat_enabled: false,
    sweep_status: { last_run_at: null, host_count: 0 },
    interception_controller_is_up: false,
  },
  household: {
    household_time_zone: 'America/New_York',
    household_time_zone_unset: false,
    optigate_hostname_prefix: 'optigate',
  },
  devices: { device_stale_days: null, stale_devices: [] },
  ...over,
});

/** Serves the page; records every write as [method path, body]. */
export function serveSettings(body: SettingsView = settings()) {
  const writes: [string, unknown][] = [];
  const record = async (request: Request) => {
    const path = new URL(request.url).pathname.replace('/api/v1', '');
    const payload: unknown = await request.json();
    writes.push([`${request.method} ${path}`, payload]);
  };
  server.use(
    http.get('/api/v1/filter-lists', () =>
      HttpResponse.json({ items: [], update_requested_at: null, rewrite_scope: 'own' }),
    ),
    http.get('/api/v1/filter-lists/rules', () =>
      HttpResponse.json({ items: [], max_kib: 2048, max_lines: 50000 }),
    ),
    http.get('/api/v1/local-names', () =>
      HttpResponse.json({
        items: [],
        optigate_hostname: 'optigate.home',
        optigate_address: null,
      }),
    ),
    http.get('/api/v1/settings', () => HttpResponse.json(body)),
    http.get('/api/v1/settings/optigate-rewrite-status', () =>
      HttpResponse.json({ status: 'live', host: 'optigate.home', address: '192.168.1.200' }),
    ),
    http.all('/api/v1/settings/*', async ({ request }) => {
      await record(request);
      return notice('settings.saved', 'Saved.', { admin_username: 'parent' });
    }),
    http.post('/api/v1/devices/*', async ({ request }) => {
      await record(request);
      return notice('settings.saved', 'Saved.');
    }),
  );
  return writes;
}
