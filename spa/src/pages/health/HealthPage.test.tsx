import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { HealthView, Interception, Subsystem } from '@/api/endpoints/health';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { HealthHostPage, HealthInterceptionPage } from './HealthPages';

/** The two detail pages together: the cards these tests check were one page
 *  until the Health page was split (Overview has its own tests). */
function HealthPage() {
  return (
    <>
      <HealthInterceptionPage />
      <HealthHostPage />
    </>
  );
}

const AT = '2026-09-29T18:00:05Z';

const sub = (over: Partial<Subsystem> = {}): Subsystem => ({
  mode: 'running',
  stale: false,
  up: true,
  badge: 'allowed',
  last_healthy_at: AT,
  ...over,
});

function interception(over: Partial<Interception> = {}): Interception {
  return {
    controller: {
      ...sub(),
      fail_open_reason: null,
      applied_generation: 812,
      toggle_command: 'docker compose stop controller arp-worker',
    },
    nftables: {
      ...sub(),
      fail_reason: null,
      toggle_command: 'docker compose stop nftables-manager',
    },
    sni_router: { ...sub(), fail_reason: null, relay_problem: null },
    ...over,
  };
}

function view(over: Partial<HealthView> = {}): HealthView {
  return {
    summary: [],
    stale_after_seconds: 30,
    sni_router_stale_after_seconds: 90,
    interception: null,
    sni_router_extras: {
      login_problem: null,
      live_stats: null,
      stats_url: 'http://192.168.1.200:8404/haproxy-stats',
    },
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
    ...over,
  };
}

function serve(body: HealthView) {
  server.use(http.get('/api/v1/health', () => HttpResponse.json(body)));
}

function card(title: string) {
  const heading = screen.getByRole('heading', { name: new RegExp(`^${title}`) });
  const root = heading.closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error(`no card for ${title}`);
  return within(root);
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('HealthPage — interception layer', () => {
  it('shows "Not running" when there is no runtime row', async () => {
    serve(view());
    renderPage(<HealthPage />);
    expect(await screen.findByRole('heading', { name: 'Interception layer' })).toBeInTheDocument();
    expect(screen.getByText(/Not running\./)).toBeInTheDocument();
    expect(screen.getByText(/Not running\./)).toHaveTextContent(
      'docker compose --profile interception up -d',
    );
    expect(screen.queryByRole('heading', { name: /Device tracking/ })).not.toBeInTheDocument();
  });

  it('shows the three subsystem cards when healthy, with generation and toggle commands', async () => {
    serve(view({ interception: interception() }));
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Device tracking & blocking/ });
    const controller = card('Device tracking & blocking');
    expect(controller.getByText('running')).toBeInTheDocument();
    expect(controller.getByText(/last healthy/)).toHaveTextContent('09/29/2026, 2:00 PM EDT');
    expect(controller.getByText('Applied ARP-worker generation: 812.')).toBeInTheDocument();
    expect(
      controller.getByText('Currently running -- to turn it off, run on the host:'),
    ).toBeInTheDocument();
    expect(controller.getByText('docker compose stop controller arp-worker')).toBeInTheDocument();
    expect(
      card('Traffic redirection').getByText('docker compose stop nftables-manager'),
    ).toBeInTheDocument();
    expect(
      card('SNI routing').getByRole('link', { name: /Open HAProxy's own stats page/ }),
    ).toHaveAttribute('href', 'http://192.168.1.200:8404/haproxy-stats');
  });

  it('renders every variant: fail-open, stale, never healthy, running with a problem', async () => {
    serve(
      view({
        interception: interception({
          controller: {
            ...sub({ mode: 'fail_open', badge: 'blocked' }),
            fail_open_reason: 'arp-worker unreachable',
            applied_generation: 1,
            toggle_command: 'docker compose stop controller arp-worker',
          },
          nftables: {
            ...sub(),
            fail_reason: 'masquerade not set',
            toggle_command: 'docker compose stop nftables-manager',
          },
          sni_router: {
            ...sub({ stale: true, up: false, badge: 'pending' }),
            fail_reason: null,
            relay_problem: null,
          },
        }),
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Device tracking/ });
    const controller = card('Device tracking & blocking');
    expect(controller.getByText('fail_open')).toBeInTheDocument();
    expect(controller.getByText(/Fail-open: devices are NOT being tracked/)).toBeInTheDocument();
    expect(controller.getByText(/Reason: arp-worker unreachable\./)).toBeInTheDocument();
    expect(controller.queryByText(/Applied ARP-worker generation/)).not.toBeInTheDocument();
    expect(card('Traffic redirection').getByText(/masquerade not set/)).toBeInTheDocument();
    const sni = card('SNI routing');
    expect(sni.getByText('stale')).toBeInTheDocument();
    expect(
      sni.getByText(/last reported healthy over 30s ago, but its status is still "running"/),
    ).toBeInTheDocument();
  });

  it('a never-healthy subsystem says so', async () => {
    serve(
      view({
        interception: interception({
          controller: {
            ...sub({ mode: 'stopped', up: false, badge: 'mode-trusted', last_healthy_at: null }),
            fail_open_reason: null,
            applied_generation: 0,
            toggle_command: 'docker compose up -d controller arp-worker',
          },
        }),
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Device tracking/ });
    const controller = card('Device tracking & blocking');
    expect(controller.getByText(/Never reported healthy yet/)).toBeInTheDocument();
    expect(
      controller.getByText('Currently off -- to turn it on, run on the host:'),
    ).toBeInTheDocument();
  });

  it('copies a host command', async () => {
    const writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue();
    // jsdom has no clipboard; define just that property for this test.
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    serve(view({ interception: interception() }));
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Device tracking/ });
    await userEvent.click(
      card('Device tracking & blocking').getByRole('button', { name: 'Copy command' }),
    );
    expect(writeText).toHaveBeenCalledWith('docker compose stop controller arp-worker');
    expect(
      await card('Device tracking & blocking').findByRole('button', { name: 'Copied' }),
    ).toBeInTheDocument();
  });
});

describe('HealthPage — sni-router extras', () => {
  it('shows the relay problem, the login problem and the connection counts', async () => {
    serve(
      view({
        interception: interception({
          sni_router: { ...sub(), fail_reason: null, relay_problem: 'connect: connection refused' },
        }),
        sni_router_extras: {
          login_problem:
            "sni-router hasn't picked up the login saved on the Settings page, so its stats page still uses the previous one. Restarting the sni-router container applies it.",
          live_stats: { squid_backend: 120, direct_backend: 4410 },
          stats_url: 'http://192.168.1.200:8404/haproxy-stats',
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /SNI routing/ });
    const sni = card('SNI routing');
    expect(sni.getByText(/Relay broken/).parentElement).toHaveTextContent(
      'connect: connection refused',
    );
    expect(sni.getByText(/Stats-page login not applied/).parentElement).toHaveTextContent(
      "sni-router hasn't picked up the login",
    );
    expect(sni.getByText(/Connections since this container last started/)).toHaveTextContent(
      '120 to Squid, 4410 relayed directly',
    );
  });

  it('omits the counts line until something was captured', async () => {
    serve(view({ interception: interception() }));
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /SNI routing/ });
    expect(card('SNI routing').queryByText(/Connections since/)).not.toBeInTheDocument();
  });
});

describe('HealthPage — DNS pinning', () => {
  it('is off by default, with a button to start report-only checking', async () => {
    serve(view());
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /DNS-pinned connections/ });
    const pin = card('DNS-pinned connections');
    expect(pin.getByText('off')).toBeInTheDocument();
    expect(pin.getByRole('button', { name: 'Start report-only checking' })).toBeInTheDocument();
    expect(pin.queryByRole('table')).not.toBeInTheDocument();
  });

  it.each([
    [{ status: null }, /waiting for nftables-manager's first report/],
    [
      {
        stale: true,
        status: { at: AT, learner_alive: true, addresses: 1, replies: 1, snapshot_error: null },
      },
      /no report from nftables-manager since 09\/29\/2026, 2:00 PM EDT/,
    ],
    [
      { status: { at: AT, learner_alive: false, addresses: 1, replies: 1, snapshot_error: null } },
      /the DNS reader isn't running/,
    ],
    [
      {
        status: {
          at: AT,
          learner_alive: true,
          addresses: 1520,
          replies: 8800,
          snapshot_error: null,
        },
      },
      /checking\. 1520 addresses learned from 8800 DNS replies/,
    ],
  ])('status variant %#', async (over, text) => {
    serve(view({ dns_pinning: { ...view().dns_pinning, mode: 'report', ...over } }));
    renderPage(<HealthPage />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(card('DNS-pinned connections').getByText('report only')).toBeInTheDocument();
  });

  it('shows a snapshot error, and says when nothing was recorded', async () => {
    serve(
      view({
        dns_pinning: {
          ...view().dns_pinning,
          mode: 'report',
          status: {
            at: AT,
            learner_alive: true,
            addresses: 3,
            replies: 9,
            snapshot_error: 'nft list timed out',
          },
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /DNS-pinned connections/ });
    const pin = card('DNS-pinned connections');
    expect(
      pin.getByText("Couldn't read the latest results: nft list timed out"),
    ).toBeInTheDocument();
    expect(pin.getByText('Nothing recorded in the last 24 hours.')).toBeInTheDocument();
    expect(pin.queryByRole('table')).not.toBeInTheDocument();
  });

  it('turns checking off with {"mode": "off"} and shows the notice', async () => {
    let sent: unknown;
    server.use(
      http.post('/api/v1/health/dns-pinning', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          notice: {
            code: 'health.dns_pinning.off',
            text: 'DNS-pinned connection checking is off.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    serve(
      view({
        dns_pinning: {
          ...view().dns_pinning,
          mode: 'report',
          status: { at: AT, learner_alive: true, addresses: 1, replies: 1, snapshot_error: null },
        },
      }),
    );
    renderPage(<HealthPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    expect(sent).toEqual({ mode: 'off' });
    expect(await screen.findByText('DNS-pinned connection checking is off.')).toBeInTheDocument();
  });

  it('lists findings with device links, sortable by attempts', async () => {
    const row = (dst: string, attempts: number, id: number | null) => ({
      device_id: id,
      device_name: id ? `Device ${String(id)}` : null,
      device_ip: '192.168.1.40',
      dst_ip: dst,
      traffic: 'HTTPS',
      attempts,
      last_attempt: AT,
    });
    serve(
      view({
        dns_pinning: {
          mode: 'report',
          stale: false,
          total: 7,
          shown_limit: 50,
          status: { at: AT, learner_alive: true, addresses: 1, replies: 1, snapshot_error: null },
          rows: [row('142.250.1.1', 3, 7), row('1.1.1.1', 9, null)],
        },
      }),
    );
    renderPage(<HealthPage />);
    expect(await screen.findByRole('link', { name: 'Device 7' })).toHaveAttribute(
      'href',
      '/devices/7',
    );
    expect(
      screen.getByText(
        '2 of 7 shown, most attempts first; each is kept for 24 hours after its latest attempt.',
      ),
    ).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'DNS-pinned connections' });
    await userEvent.click(within(table).getByRole('button', { name: 'Attempts' }));
    const firstRow = within(table).getAllByRole('row')[1];
    expect(firstRow).toHaveTextContent('142.250.1.1');
  });

  it('while off, earlier findings are folded away until asked for', async () => {
    serve(
      view({
        dns_pinning: {
          mode: 'off',
          stale: false,
          total: 312,
          shown_limit: 50,
          status: { at: AT, learner_alive: true, addresses: 1, replies: 1, snapshot_error: null },
          rows: [
            {
              device_id: null,
              device_name: null,
              device_ip: '192.168.1.40',
              dst_ip: '1.1.1.1',
              traffic: 'HTTPS',
              attempts: 4,
              last_attempt: AT,
            },
          ],
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /DNS-pinned connections/ });
    const pin = card('DNS-pinned connections');
    expect(pin.queryByRole('table')).not.toBeInTheDocument();
    const show = pin.getByRole('button', {
      name: 'Show 312 findings from before checking was turned off (they expire within 24 hours)',
    });
    expect(show).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(show);
    expect(pin.getByRole('table', { name: 'DNS-pinned connections' })).toHaveTextContent('1.1.1.1');
    await userEvent.click(pin.getByRole('button', { name: 'Hide the earlier findings' }));
    expect(pin.queryByRole('table')).not.toBeInTheDocument();
  });
});

describe('HealthPage — NIC', () => {
  it('says when no NIC is visible', async () => {
    serve(view());
    renderPage(<HealthPage />);
    expect(
      await screen.findByText(/Not available -- this container can't see/),
    ).toBeInTheDocument();
  });

  it('shows RPS off, lifetime and since-baseline counters, and resets them', async () => {
    let posted = false;
    server.use(
      http.post('/api/v1/health/nic-baseline', () => {
        posted = true;
        return HttpResponse.json({
          notice: {
            code: 'health.nic.reset',
            text: 'x',
            params: { interface: 'enp1s0' },
            level: 'success',
          },
        });
      }),
    );
    serve(
      view({
        nic: {
          available: true,
          interface: 'enp1s0',
          rps_enabled: false,
          rx_missed_errors: 40,
          rx_dropped: 12,
          baseline_set_at: AT,
          rx_missed_errors_since_baseline: 3,
          rx_dropped_since_baseline: 0,
          counters_reset_since_baseline: true,
          interface_changed_since_baseline: false,
          rx_packets: 40_000_000,
          rx_packets_since_baseline: 2_000_000,
          loss: { lost: 3, packets: 2_000_000, rate: 0.0000015, basis: 'since_reset' },
        },
      }),
    );
    renderPage(<HealthPage />);
    const nic = await waitFor(() => card('NIC load balancing'));
    expect(nic.getByText('RPS not enabled')).toBeInTheDocument();
    expect(nic.getByText(/A single-queue NIC funnels/)).toBeInTheDocument();
    expect(nic.getByText(/lifetime/)).toHaveTextContent('40 missed, 12 dropped');
    expect(nic.getByText(/Since counters were last reset/)).toHaveTextContent(
      '(09/29/2026, 2:00 PM EDT): 3 missed, 0 dropped',
    );
    expect(nic.getByText(/Loss rate since the reset/)).toHaveTextContent(
      'Loss rate since the reset: <0.01% of packets received (3 of 2,000,003).',
    );
    expect(nic.getByText(/A few missed packets are normal/)).toBeInTheDocument();
    expect(
      nic.getByText(/the raw counters are now lower than the stored baseline/),
    ).toBeInTheDocument();
    await userEvent.click(nic.getByRole('button', { name: 'Reset counters' }));
    await waitFor(() => {
      expect(posted).toBe(true);
    });
    expect(await screen.findByText('NIC counters reset for enp1s0.')).toBeInTheDocument();
  });
});

describe('HealthPage — host services', () => {
  it('not-installed states show their install commands', async () => {
    serve(view());
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Diagnostic poller/ });
    expect(card('Diagnostic poller').getByText('not installed')).toBeInTheDocument();
    expect(
      card('Diagnostic poller').getByText(
        'sudo systemctl daemon-reload && sudo systemctl enable --now optigate-diagnostic-poller',
      ),
    ).toBeInTheDocument();
    expect(
      card('IPv6 on the network').getByText(
        'sudo systemctl daemon-reload && sudo systemctl enable --now optigate-ipv6-watch',
      ),
    ).toBeInTheDocument();
    expect(card('Device performance').getByText('not available')).toBeInTheDocument();
    expect(card('Host tuning').getByText('not available')).toBeInTheDocument();
  });

  it('a running poller and all-correct host tuning', async () => {
    serve(
      view({
        diagnostic_poller: {
          state: 'running',
          age_seconds: 4,
          last_heartbeat: AT,
          interface: 'enp1s0',
        },
        host_tuning: {
          state: 'ok',
          checked_at: AT,
          checks: [
            {
              name: 'net.core.rps_sock_flow_entries',
              expected: '32768',
              actual: '32768',
              ok: true,
              critical: false,
              effect: null,
            },
          ],
          bad_count: 0,
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Diagnostic poller/ });
    const poller = card('Diagnostic poller');
    expect(poller.getByText('running')).toBeInTheDocument();
    expect(poller.getByText(/last heartbeat 09\/29\/2026, 2:00:/)).toBeInTheDocument();
    const tuning = card('Host tuning');
    expect(tuning.getByText('all correct')).toBeInTheDocument();
    expect(tuning.getByText(/1 setting matches, last checked/)).toBeInTheDocument();
  });

  it('formats ages on the client (stale poller)', async () => {
    serve(
      view({
        diagnostic_poller: {
          state: 'stale',
          age_seconds: 400,
          last_heartbeat: AT,
          interface: null,
        },
      }),
    );
    renderPage(<HealthPage />);
    expect(await screen.findByText(/no heartbeat for 6 minutes/)).toBeInTheDocument();
  });

  it('device warnings (critical in bold), rows with check badges, row labels', async () => {
    serve(
      view({
        device_performance: {
          state: 'warning',
          checked_at: AT,
          warnings: [
            { message: 'Disk / is 95% full', critical: false },
            {
              message: '1 uncorrected memory error(s) since boot -- the RAM may be failing',
              critical: true,
            },
          ],
          rows: [
            { what: 'Disk', value: '/: 95% used of 95.4 GB', warn: true },
            { what: 'Uptime', value: '1 d 1 h', warn: false },
          ],
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /Device performance/ });
    const device = card('Device performance');
    expect(device.getByText('2 warnings')).toBeInTheDocument();
    expect(device.getByText(/uncorrected memory error/).tagName).toBe('STRONG');
    expect(device.getByRole('rowheader', { name: 'Disk' })).toBeInTheDocument();
    expect(device.getAllByText('check')).toHaveLength(1);
    expect(device.getByText(/A temperature is flagged within 10 °C/)).toBeInTheDocument();
  });

  it('IPv6 exposed: findings, Orbi instructions, announcer table', async () => {
    serve(
      view({
        ipv6: {
          state: 'exposed',
          age_seconds: 5,
          iface: 'enp1s0',
          checked_at: AT,
          findings: [
            {
              message:
                "fe80::1 is announcing an IPv6 DNS server (2001:db8::53). Devices that use it look names up without AdGuard, so DNS blocking doesn't apply to them.",
              critical: true,
            },
          ],
          rows: [
            {
              source: 'fe80::1',
              mac: 'aa:bb:cc:dd:ee:ff',
              offers: 'DNS server 2001:db8::53; a route to the internet',
              last_seen: AT,
              critical: true,
            },
          ],
          asked: { at: AT, ok: false, result: 'sendmsg failed' },
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /IPv6 on the network/ });
    const ipv6 = card('IPv6 on the network');
    expect(ipv6.getByText('IPv6 is on')).toBeInTheDocument();
    expect(ipv6.getByText(/turn IPv6 off in the router/)).toBeInTheDocument();
    expect(ipv6.getByRole('table', { name: 'IPv6 on the network' })).toHaveTextContent(
      'DNS server 2001:db8::53; a route to the internet',
    );
    expect(
      ipv6.getByText(/The last request for announcements failed \(sendmsg failed\)/),
    ).toBeInTheDocument();
  });

  it.each([
    [
      'clear',
      'none seen',
      /nothing on enp1s0 is announcing IPv6 \(routers last asked 09\/29\/2026, 2:00 PM EDT\)/,
    ],
    ['notice', 'local IPv6 only', /IPv6 is being announced on enp1s0, but not in a way/],
  ] as const)('IPv6 %s state', async (state, badge, text) => {
    serve(
      view({
        ipv6: {
          state,
          age_seconds: 5,
          iface: 'enp1s0',
          checked_at: AT,
          findings: [],
          rows: [],
          asked: { at: AT, ok: true, result: 'ok' },
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /IPv6 on the network/ });
    const ipv6 = card('IPv6 on the network');
    expect(ipv6.getByText(badge)).toBeInTheDocument();
    expect(ipv6.getByText(badge).closest('.MuiStack-root')).toHaveTextContent(text);
    expect(ipv6.getByText(/OptiGate filters IPv4 only/)).toBeInTheDocument();
    expect(ipv6.queryByText(/turn IPv6 off in the router/)).not.toBeInTheDocument();
  });

  it('host tuning drift: wrong badge with its effect, and the re-apply commands', async () => {
    serve(
      view({
        host_tuning: {
          state: 'drift',
          checked_at: AT,
          checks: [
            {
              name: 'net.netfilter.nf_conntrack_tcp_be_liberal',
              expected: '1',
              actual: '0',
              ok: false,
              critical: true,
              effect: 'downloads start, then slowly stall (packets wrongly marked invalid)',
            },
            {
              name: 'net.core.rps_sock_flow_entries',
              expected: '32768',
              actual: '32768',
              ok: true,
              critical: false,
              effect: null,
            },
          ],
          bad_count: 1,
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: 'Host tuning' });
    const tuning = card('Host tuning');
    expect(tuning.getByText('1 wrong')).toBeInTheDocument();
    expect(tuning.getByText(/2 settings checked/)).toBeInTheDocument();
    expect(tuning.getByText(/downloads start, then slowly stall/)).toBeInTheDocument();
    expect(
      tuning.getByText('sudo systemctl restart optigate-nic-tuning.service'),
    ).toBeInTheDocument();
  });

  it('ARP stalls: tracking badge, Settings link (classic page), incidents with duration', async () => {
    serve(
      view({
        arp_stalls: {
          detector_enabled: true,
          incidents: [
            {
              target_ip: '192.168.1.9',
              target_mac: 'aa:bb',
              device_label: 'TV',
              note: null,
              stalled_sent_count: 5,
              resumed_sent_count: 9,
              started_at: '2026-09-29T18:00:00Z',
              ended_at: '2026-09-29T18:04:12Z',
              end_seen: true,
            },
            {
              target_ip: '192.168.1.10',
              target_mac: 'cc:dd',
              device_label: null,
              note: null,
              stalled_sent_count: 5,
              resumed_sent_count: null,
              started_at: AT,
              ended_at: null,
              end_seen: true,
            },
            {
              target_ip: '192.168.1.11',
              target_mac: 'ee:ff',
              device_label: null,
              note: 'end not seen: the controller restarted while this was open',
              stalled_sent_count: 5,
              resumed_sent_count: null,
              started_at: '2026-09-26T18:00:00Z',
              ended_at: '2026-09-29T18:00:00Z',
              end_seen: false,
            },
          ],
        },
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: /ARP-poisoning stalls/ });
    const arp = card('ARP-poisoning stalls');
    expect(arp.getByText('tracking')).toBeInTheDocument();
    expect(arp.getByRole('link', { name: 'Settings → Network' })).toHaveAttribute(
      'href',
      '/settings/network',
    );
    expect(arp.getByText('4m 12s')).toBeInTheDocument();
    expect(arp.getByText('recovered')).toBeInTheDocument();
    expect(arp.getAllByText('ongoing')).toHaveLength(2); // duration + outcome
    // Closed by a controller restart: no made-up 3-day duration.
    expect(arp.getByText('unknown')).toBeInTheDocument();
    expect(arp.getByText('end not seen (controller restarted)')).toBeInTheDocument();
  });
});

describe('HealthPage — polling', () => {
  it('refreshes every 15 seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let requests = 0;
    server.use(
      http.get('/api/v1/health', () => {
        requests++;
        return HttpResponse.json(view());
      }),
    );
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: 'Interception layer' });
    expect(requests).toBe(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_500);
    });
    await waitFor(() => {
      expect(requests).toBe(2);
    });
  });
});

describe('HealthPage — Report log', () => {
  it('says the Report is complete when nothing was dropped', async () => {
    serve(view());
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: 'Interception layer' });
    const log = card('Report log');
    expect(log.getByText('complete')).toBeInTheDocument();
    expect(log.getByText('No Report rows have been dropped.')).toBeInTheDocument();
    expect(log.queryByText('Last dropped:')).not.toBeInTheDocument();
  });

  it('shows how many rows were dropped and when', async () => {
    serve(view({ report_log: { dropped: 12, last_dropped_at: '2026-10-08T12:00:00Z' } }));
    renderPage(<HealthPage />);
    await screen.findByRole('heading', { name: 'Interception layer' });
    const log = card('Report log');
    expect(log.getByText('has gaps')).toBeInTheDocument();
    expect(log.getByText('12 Report rows were dropped.')).toBeInTheDocument();
    expect(log.getByText(/Last dropped:/)).toBeInTheDocument();
  });
});
