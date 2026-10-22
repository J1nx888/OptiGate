import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AreaStatus, HealthView } from '@/api/endpoints/health';
import health from '@/i18n/locales/en/health.json';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { HealthHostPage, HealthInterceptionPage, HealthOverviewPage } from './HealthPages';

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
  ok('dns_pinning', 'none_found', 'interception', 'dns-pinning'),
  ok('arp_stalls', 'none', 'interception', 'arp-stalls'),
  ok('report_log', 'complete', 'interception', 'report-log'),
  ok('nic', 'ok', 'host', 'nic'),
  ok('poller', 'running', 'host', 'poller'),
  ok('device', 'ok', 'host', 'device'),
  ok('ipv6', 'clear', 'host', 'ipv6'),
  ok('tuning', 'ok', 'host', 'tuning'),
];

function view(summary: AreaStatus[] = SUMMARY): HealthView {
  return {
    summary,
    stale_after_seconds: 30,
    sni_router_stale_after_seconds: 90,
    interception: null,
    sni_router_extras: { login_problem: null, live_stats: null, stats_url: '' },
    dns_pinning: { mode: 'off', stale: false, total: 0, shown_limit: 50, status: null, rows: [] },
    arp_stalls: { detector_enabled: true, incidents: [] },
    report_log: { dropped: 0, last_dropped_at: null },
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

describe('HealthOverviewPage', () => {
  it('the banner names each problem as a link to its card', async () => {
    serve(withProblems());
    renderWithRouter([{ path: '/', element: <HealthOverviewPage /> }]);
    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent('1 thing needs fixing.');
    expect(within(banner).getByRole('link', { name: 'Filtering interruptions' })).toHaveAttribute(
      'href',
      '/health/interception#arp-stalls',
    );
    expect(banner).toHaveTextContent('Worth a look:');
    expect(within(banner).getByRole('link', { name: 'System tuning' })).toHaveAttribute(
      'href',
      '/health/host#tuning',
    );
  });

  it('a tile says what is wrong and what is affected', async () => {
    serve(withProblems());
    renderWithRouter([{ path: '/', element: <HealthOverviewPage /> }]);
    const arp = await screen.findByRole('region', { name: 'Filtering interruptions' });
    expect(arp).toHaveTextContent('Problem');
    expect(arp).toHaveTextContent("hasn't recovered yet");
    expect(arp).toHaveTextContent('Affected: iPad (192.168.1.200)');
    expect(within(arp).getByRole('link', { name: 'See details' })).toHaveAttribute(
      'href',
      '/health/interception#arp-stalls',
    );
    // A healthy tile lists nothing affected.
    expect(screen.getByRole('region', { name: 'Network card' })).not.toHaveTextContent('Affected');
  });

  it('says so when everything is fine', async () => {
    serve(view());
    renderWithRouter([{ path: '/', element: <HealthOverviewPage /> }]);
    expect(await screen.findByText('Everything looks healthy.')).toBeInTheDocument();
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
  renderWithRouter([{ path: '/', element: <HealthOverviewPage /> }]);
  const tile = await screen.findByRole('region', { name: 'Network card' });
  expect(tile).toHaveTextContent(
    '0.02% of packets missed (8000 packets) — normal for short full-speed bursts.',
  );
  expect(tile).toHaveTextContent('OK');
});

describe('detail pages', () => {
  it('a card with a problem gets a note above it saying what is wrong', async () => {
    serve(withProblems());
    renderWithRouter([{ path: '/', element: <HealthInterceptionPage /> }]);
    const section = await screen.findByRole('region', { name: 'Filtering interruptions' });
    const note = within(section).getByRole('alert');
    expect(note).toHaveTextContent("hasn't recovered yet");
    expect(note).toHaveTextContent('iPad (192.168.1.200)');
    expect(section).toHaveAttribute('id', 'arp-stalls');
    // The healthy parts have no note.
    expect(
      within(screen.getByRole('region', { name: "Devices skipping OptiGate's DNS" })).queryByRole(
        'alert',
      ),
    ).not.toBeInTheDocument();
  });

  it('jumps to the card the Overview linked to', async () => {
    serve(withProblems());
    const scrolled: string[] = [];
    Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
      scrolled.push(this.id);
    };
    renderWithRouter(
      [{ path: '/health/host', element: <HealthHostPage /> }],
      '/health/host#tuning',
    );
    await waitFor(() => {
      expect(scrolled).toContain('tuning');
    });
  });
});

it('every state the server can send has wording', () => {
  // Mirrors services/health.health_summary's states.
  const possible: Record<string, string[]> = {
    filtering: ['running', 'degraded', 'stale', 'fail_open', 'not_running'],
    dns_pinning: ['off', 'stale', 'devices_found', 'none_found'],
    arp_stalls: ['off', 'ongoing', 'recent', 'unclosed', 'none'],
    report_log: ['complete', 'dropping', 'dropped_before'],
    nic: ['not_reported', 'minor_loss', 'packets_lost', 'heavy_loss', 'ok'],
    poller: ['running', 'stale', 'not_installed'],
    device: ['ok', 'warning', 'stale', 'not_installed'],
    ipv6: ['clear', 'notice', 'exposed', 'stale', 'not_installed'],
    tuning: ['ok', 'drift', 'stale', 'not_installed'],
  };
  const states = health.overview.states as Record<string, Record<string, string>>;
  for (const [area, list] of Object.entries(possible)) {
    for (const state of list) {
      const keys = Object.keys(states[area] ?? {});
      expect(
        keys.some((k) => k === state || k.startsWith(`${state}_`)),
        `${area}.${state}`,
      ).toBe(true);
    }
  }
});
