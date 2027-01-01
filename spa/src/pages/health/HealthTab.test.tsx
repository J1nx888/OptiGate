import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { AreaStatus, HealthView } from '@/api/endpoints/health';
import health from '@/i18n/locales/en/health.json';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';
import { useUiStore } from '@/stores/uiStore';

import { HealthTab } from './HealthTab';

// The rules that decide each part's status are the server's
// (tests/test_health_summary.py); these tests check what the pages show.

const ok = (
  area: AreaStatus['area'],
  state: string,
  page: 'interception' | 'host',
  anchor: string,
) => ({ area, tone: 'ok', state, count: 0, items: [], params: {}, page, anchor }) as AreaStatus;

const SUMMARY: AreaStatus[] = [
  ok('filtering', 'running', 'interception', 'interception'),
  ok('dns', 'running', 'interception', 'dns'),
  ok('dns_pinning', 'none_found', 'interception', 'dns-pinning'),
  ok('arp_stalls', 'none', 'interception', 'arp-stalls'),
  ok('report_log', 'complete', 'interception', 'report-log'),
  ok('category_lists', 'full', 'interception', 'category-lists'),
  ok('nic', 'ok', 'host', 'nic'),
  ok('poller', 'running', 'host', 'poller'),
  ok('device', 'ok', 'host', 'device'),
  ok('ipv6', 'clear', 'host', 'ipv6'),
  ok('tuning', 'ok', 'host', 'tuning'),
  ok('safety_checker', 'running', 'host', 'safety-checker'),
];

function view(summary: AreaStatus[] = SUMMARY): HealthView {
  return {
    summary,
    stale_after_seconds: 30,
    sni_router_stale_after_seconds: 90,
    interception: null,
    dns: {
      state: 'running',
      configured: true,
      technitium_reachable: true,
      status: 'fresh',
      at: '2026-10-02T18:00:00Z',
      started_at: '2026-10-02T17:00:00Z',
      plugin_version: '1.0.0',
      policy_version: 'a'.repeat(64),
      policy_applied: true,
      policy_error: null,
      counters: { queries: 10 },
      skipped_regex: [],
      skipped_regex_count: 0,
      events_dropped: 0,
      technitium: null,
      tone: 'ok',
      alert: null,
    },
    interception_off: null,
    sni_router_extras: { live_stats: null, stats_url: '' },
    dns_pinning: {
      mode: 'off',
      stale: false,
      total: 0,
      counts: { recorded: 0, blocked: 0, expected: 0 },
      blocking_devices: 0,
      shown_limit: 50,
      status: null,
      rows: [],
    },
    arp_stalls: { detector_enabled: true, incidents: [] },
    report_log: { dropped: 0, last_dropped_at: null },
    category_lists: { subscriptions: 18, empty: [], download_requested_at: null },
    nic: {
      available: false,
      interface: null,
      rps_enabled: null,
      rx_missed_errors: null,
      rx_dropped: null,
      baseline_set_at: null,
      rx_missed_errors_since_baseline: null,
      rx_dropped_since_baseline: null,
      counters_reset_since_baseline: false,
      interface_changed_since_baseline: false,
      rx_packets: null,
      rx_packets_since_baseline: null,
      loss: null,
    },
    nic_live: {
      on: false,
      minutes_left: 0,
      until: null,
      started_at: null,
      duration_seconds: 3600,
      total: 0,
      lossy_total: 0,
      chart: [],
      lossy: [],
    },
    diagnostic_poller: {
      state: 'not_installed',
      age_seconds: null,
      last_heartbeat: null,
      interface: null,
    },
    device_performance: { state: 'not_installed', checked_at: null, warnings: [], rows: [] },
    ipv6: {
      state: 'not_installed',
      age_seconds: null,
      iface: null,
      checked_at: null,
      findings: [],
      rows: [],
      asked: null,
    },
    host_tuning: { state: 'not_installed', checked_at: null, checks: [], bad_count: 0 },
    safety_checker: { state: 'running', phones: [] },
    thresholds: { temp_warn_margin_c: 10, disk_warn_percent: 90 },
  };
}

const withProblems = () =>
  view(
    SUMMARY.map((a) =>
      a.area === 'arp_stalls'
        ? { ...a, tone: 'bad', state: 'ongoing', count: 1, items: ['iPad (192.168.1.200)'] }
        : a.area === 'tuning'
          ? { ...a, tone: 'warn', state: 'drift', count: 1, items: ['rp_filter'] }
          : a,
    ),
  );

function serve(body: HealthView) {
  server.use(http.get('/api/v1/health', () => HttpResponse.json(body)));
}

const renderTab = (path = '/system') => renderPage(<HealthTab />, { path, pattern: '/system' });

/** A part's row, by its name. */
async function findRow(name: string) {
  const title = await screen.findByText(name);
  const row = title.closest('li');
  if (!row) throw new Error(`${name} has no row`);
  return row;
}

const scrolled: string[] = [];

beforeEach(() => {
  useUiStore.setState({ openSections: {} });
  scrolled.length = 0;
  Element.prototype.scrollIntoView = vi.fn(function (this: Element) {
    scrolled.push(this.id);
  });
});

describe('HealthTab', () => {
  it('names what needs a look first, with what to do about it', async () => {
    serve(withProblems());
    renderTab();
    const title = '1 thing needs fixing. 1 thing is worth a look.';
    const rows = within(await screen.findByRole('list', { name: title })).getAllByRole('listitem');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('Filtering interruptions');
    expect(rows[0]).toHaveTextContent('Problem');
    expect(rows[0]).toHaveTextContent("hasn't recovered yet");
    expect(rows[0]).toHaveTextContent('Affected: iPad (192.168.1.200)');
    expect(rows[1]).toHaveTextContent('System tuning');
    expect(rows[1]).toHaveTextContent('Check');
  });

  it('a part says what to do first, and asks for its cards only when they are opened', async () => {
    const asked: (string | null)[] = [];
    server.use(
      http.get('/api/v1/health', ({ request }) => {
        asked.push(new URL(request.url).searchParams.get('page'));
        return HttpResponse.json(withProblems());
      }),
    );
    renderTab();
    const row = within(await findRow('System tuning'));
    expect(asked).toEqual(['overview']);
    await userEvent.click(row.getByRole('button', { name: 'What to do: System tuning' }));
    expect(row.getByText(/^Downloads may slow down or stop halfway/)).toBeInTheDocument();
    expect(asked).toEqual(['overview']);
    await userEvent.click(row.getByRole('button', { name: 'Technical details' }));
    expect(await row.findByRole('heading', { name: /^Host tuning/ })).toBeInTheDocument();
    expect(asked).toEqual(['overview', 'host']);
  });

  it('folds the parts that work, and counts apart what is off', async () => {
    serve(
      view(
        SUMMARY.map((a) =>
          a.area === 'dns_pinning' ? { ...a, tone: 'off' as const, state: 'off' } : a,
        ),
      ),
    );
    renderTab();
    expect(await screen.findByText('Everything looks healthy.')).toBeInTheDocument();
    const fold = screen.getByRole('button', { name: /^11 parts are working normally/ });
    expect(fold).toHaveTextContent('1 more is off or not set up');
    expect(fold).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(fold);
    expect(await findRow('Network card')).not.toHaveTextContent('Affected');
    expect(
      within(await findRow('Network card')).getByRole('button', {
        name: 'See details: Network card',
      }),
    ).toBeInTheDocument();
  });

  it('a link opens the part it names, and the fold it is in', async () => {
    serve(withProblems());
    renderTab('/system?tab=health#ipv6');
    const row = within(await findRow('IPv6 leaks'));
    expect(row.getByRole('button', { name: 'See details: IPv6 leaks' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(screen.getByRole('button', { name: /parts are working normally/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    // Nothing to do about a part that is fine: its cards are open at once.
    expect(row.getByRole('button', { name: 'Technical details' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(await row.findByRole('heading', { name: /^IPv6 on the network/ })).toBeInTheDocument();
    await waitFor(() => {
      expect(scrolled).toContain('ipv6');
    });
  });

  it.each([
    [
      'nothing_filtered',
      ['controller', 'worker connection lost'],
      'Nothing is being filtered right now. Affected: controller, worker connection lost',
      /^Devices at home go straight to the internet/,
    ],
    [
      'maybe_unfiltered',
      ['controller', 'worker connection lost'],
      "Part of filtering isn't working, so some devices may be online without it. Affected: controller, worker connection lost",
      /^Devices may be online without filtering, or your latest changes may not apply yet/,
    ],
    [
      'router_changed',
      ['controller'],
      "Your router looks different, so devices that join now aren't filtered. Affected: controller",
      /^It answers with another hardware address .* empty GATEWAY_MAC/,
    ],
    [
      'fail_open',
      ['nftables-manager'],
      'Filtering still follows the rules from before, but newer changes may not apply. Affected: nftables-manager',
      /^What was blocked or allowed before still is/,
    ],
  ])('filtering that is %s says what that means', async (state, items, words, advice) => {
    serve(
      view(
        SUMMARY.map((a) =>
          a.area === 'filtering' ? { ...a, tone: 'bad' as const, state, items } : a,
        ),
      ),
    );
    renderTab();
    const row = await findRow('Filtering');
    expect(row).toHaveTextContent(words);
    await userEvent.click(within(row).getByRole('button', { name: 'What to do: Filtering' }));
    expect(within(row).getByText(advice)).toBeInTheDocument();
  });

  it('live network monitoring shows the network card', async () => {
    serve(view([...SUMMARY, { ...ok('nic_live', 'on', 'host', 'nic'), tone: 'warn', count: 12 }]));
    renderTab();
    const row = within(await findRow('Live network monitoring'));
    await userEvent.click(row.getByRole('button', { name: 'What to do: Live network monitoring' }));
    await userEvent.click(row.getByRole('button', { name: 'Technical details' }));
    expect(await row.findByRole('heading', { name: /NIC load balancing/ })).toBeInTheDocument();
  });
});

it('a loss rate from the server is part of the wording', async () => {
  serve(
    view(
      SUMMARY.map((a) =>
        a.area === 'nic'
          ? { ...a, state: 'minor_loss', count: 8000, params: { rate: '0.02%' } }
          : a,
      ),
    ),
  );
  renderTab();
  const tile = await findRow('Network card');
  expect(tile).toHaveTextContent(
    '0.02% of packets missed (8000 packets) — normal for short full-speed bursts.',
  );
  expect(tile).toHaveTextContent('OK');
});

/** SUMMARY with one part replaced. */
const withArea = (area: Partial<AreaStatus> & Pick<AreaStatus, 'area'>) =>
  view(SUMMARY.map((a) => (a.area === area.area ? { ...a, ...area } : a)));

const TROUBLE =
  "Technitium isn't working properly: its DNS port gets no usable answer to a lookup of example.com.";

describe('the Technitium-trouble alert', () => {
  it('is a problem in plain words, with what to do about it', async () => {
    serve(
      withArea({
        area: 'dns',
        tone: 'bad',
        state: 'technitium_trouble',
        params: { message: TROUBLE },
      }),
    );
    renderTab();
    const row = await findRow('DNS server');
    expect(row).toHaveTextContent('Problem');
    expect(row).toHaveTextContent('The DNS server has had trouble for a few minutes.');
    expect(row).not.toHaveTextContent('Affected');
    await userEvent.click(within(row).getByRole('button', { name: 'What to do: DNS server' }));
    expect(within(row).getByText(/^Sites may not open/)).toBeInTheDocument();
    // The recorded words are technical: they wait in the card the advice names.
    expect(within(row).queryByText(TROUBLE, { exact: false })).not.toBeInTheDocument();
  });

  it("a Technitium fault is a problem in the part's own words", async () => {
    serve(withArea({ area: 'dns', tone: 'bad', state: 'unreachable' }));
    renderTab();
    const row = await findRow('DNS server');
    expect(row).toHaveTextContent("The DNS server isn't answering.");
    expect(row).toHaveTextContent('Problem');
  });
});

describe('the wording of a part', () => {
  // Mirrors services/health.health_summary's states.
  const possible: Record<string, string[]> = {
    filtering: [
      'running',
      'degraded',
      'turned_off',
      'stale',
      'nothing_filtered',
      'maybe_unfiltered',
      'fail_open',
      'router_changed',
      'not_running',
    ],
    dns: [
      'technitium_trouble',
      'running',
      'not_running',
      'unreachable',
      'status_missing',
      'status_stale',
      'policy_error',
      'no_policy',
      'policy_pending',
      'token_missing',
      'skipped_regex',
      'events_dropped',
    ],
    dns_pinning: ['off', 'stale', 'devices_found', 'none_found'],
    arp_stalls: ['off', 'ongoing', 'recent', 'unclosed', 'none'],
    report_log: ['complete', 'dropping', 'dropped_before'],
    category_lists: ['none', 'full', 'downloading', 'empty'],
    nic: ['not_reported', 'minor_loss', 'packets_lost', 'heavy_loss', 'ok'],
    nic_live: ['on'],
    poller: ['running', 'stale', 'not_installed'],
    device: ['ok', 'warning', 'stale', 'not_installed'],
    ipv6: ['clear', 'notice', 'exposed', 'stale', 'not_installed'],
    tuning: ['ok', 'drift', 'stale', 'not_installed'],
    safety_checker: ['not_needed', 'running', 'stopped', 'left_out'],
  };
  // The ones it never sends as "Check" or "Problem": there is nothing to do.
  const fine = [
    'filtering.running',
    'dns.running',
    'dns.not_running',
    'dns_pinning.off',
    'dns_pinning.none_found',
    'arp_stalls.off',
    'arp_stalls.none',
    'report_log.complete',
    'report_log.dropped_before',
    'category_lists.none',
    'category_lists.full',
    'nic.not_reported',
    'nic.minor_loss',
    'nic.ok',
    'poller.running',
    'poller.not_installed',
    'device.ok',
    'device.not_installed',
    'ipv6.clear',
    'ipv6.not_installed',
    'tuning.ok',
    'tuning.not_installed',
    'safety_checker.not_needed',
    'safety_checker.running',
  ];

  const named = (texts: Record<string, Record<string, string>>) =>
    new Set(
      Object.entries(texts).flatMap(([area, states]) =>
        Object.keys(states).map((state) => `${area}.${state.replace(/_(one|other)$/, '')}`),
      ),
    );
  const sent = Object.entries(possible).flatMap(([area, states]) =>
    states.map((state) => `${area}.${state}`),
  );

  it('covers every state the server can send', () => {
    expect([...named(health.overview.states)].sort()).toEqual([...sent].sort());
  });

  it('says what to do about every state that needs a look, and only those', () => {
    expect([...named(health.overview.advice)].sort()).toEqual(
      sent.filter((state) => !fine.includes(state)).sort(),
    );
  });
});
