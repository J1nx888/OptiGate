import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { DnsVersionJob, DnsVersionRow, DnsVersionsView } from '@/api/endpoints/dnsVersions';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { DnsVersionSetting } from './DnsVersionSetting';

const row = (version: string, over: Partial<DnsVersionRow> = {}): DnsVersionRow => ({
  version,
  bundled: false,
  running: false,
  known: false,
  problem: null,
  built: false,
  trust: null,
  source: null,
  built_at: null,
  ...over,
});

const job = (over: Partial<DnsVersionJob>): DnsVersionJob => ({
  version: '16.0.0',
  target: '16.0.0',
  phase: 'building',
  detail: '',
  log_tail: [],
  by: 'admin',
  reason: 'request',
  started_at: null,
  updated_at: null,
  ...over,
});

const view = (over: Partial<DnsVersionsView> = {}): DnsVersionsView => ({
  bundled_version: '15.6.0',
  running: {
    version: 'bundled',
    number: '15.6.0',
    bundled_version: '15.6.0',
    started_at: '2026-10-09T12:00:00Z',
  },
  selected: 'bundled',
  previous: null,
  versions: [row('16.0.0'), row('15.6.0', { bundled: true, running: true, known: true })],
  checked_at: '2026-10-09T11:00:00Z',
  check_error: null,
  check_requested_at: null,
  job: null,
  busy: false,
  last_switch: null,
  controller_up: true,
  ...over,
});

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: code, params: {}, level: 'success' } });

/** Serves the card; records every write as [method path, body]. */
function serve(body: DnsVersionsView = view()) {
  const writes: [string, unknown][] = [];
  server.use(
    http.get('/api/v1/dns/versions', () => HttpResponse.json(body)),
    http.post('/api/v1/dns/versions/switch', async ({ request }) => {
      writes.push(['POST /dns/versions/switch', await request.json()]);
      return notice('dns_versions.requested');
    }),
    http.post('/api/v1/dns/versions/check', async ({ request }) => {
      writes.push(['POST /dns/versions/check', await request.json()]);
      return notice('dns_versions.check_requested');
    }),
  );
  return writes;
}

describe('DnsVersionSetting', () => {
  it('shows what runs and switches to a newer release, from source when ticked', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<DnsVersionSetting />);
    expect(await screen.findByText(/Running Technitium/)).toHaveTextContent(
      'Running Technitium 15.6.0, bundled with OptiGate.',
    );
    const table = screen.getByRole('table', { name: 'Technitium versions' });
    const bundled = within(table).getByRole('row', { name: /15\.6\.0/ });
    expect(within(bundled).getByText('Bundled')).toBeInTheDocument();
    expect(within(bundled).getByText('Running')).toBeInTheDocument();
    const newer = within(table).getByRole('row', { name: /16\.0\.0/ });
    await user.click(within(newer).getByRole('button', { name: 'Switch' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('devices get no DNS during the switch, never unfiltered DNS');
    const fromSource = within(dialog).getByRole('checkbox', { name: 'Build from source' });
    expect(fromSource).not.toBeChecked();
    expect(dialog).toHaveTextContent('instead of downloading it from download.technitium.com');
    await user.click(fromSource);
    await user.click(within(dialog).getByRole('button', { name: 'Switch' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['POST /dns/versions/switch', { version: '16.0.0', from_source: true }],
      ]);
    });
  });

  it('goes back to the bundled release from a release built on the box', async () => {
    const writes = serve(
      view({
        running: {
          version: '16.0.0',
          number: '16.0.0',
          bundled_version: '15.6.0',
          started_at: null,
        },
        selected: '16.0.0',
        versions: [
          row('16.0.0', { running: true, built: true, trust: 'first_use', source: 'archive' }),
          row('15.6.0', { bundled: true, known: true }),
        ],
      }),
    );
    const user = userEvent.setup();
    renderPage(<DnsVersionSetting />);
    expect(await screen.findByText(/built on this box/)).toBeInTheDocument();
    expect(screen.getByText('Trusted on first download')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Use bundled' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByRole('checkbox')).toBeNull();
    await user.click(within(dialog).getByRole('button', { name: 'Switch' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['POST /dns/versions/switch', { version: 'bundled', from_source: false }],
      ]);
    });
  });

  it('shows a switch in progress and offers no other switch meanwhile', async () => {
    serve(
      view({
        busy: true,
        job: job({ detail: 'Building the OptiGate DNS App for Technitium 16.0.0.' }),
      }),
    );
    renderPage(<DnsVersionSetting />);
    expect(await screen.findByText('Building')).toBeInTheDocument();
    expect(
      screen.getByText('Technitium 16.0.0: Building the OptiGate DNS App for Technitium 16.0.0.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Switch' })).toBeDisabled();
  });

  it('explains a rollback, shows a failed check and checks again on request', async () => {
    const writes = serve(
      view({
        job: job({
          phase: 'rolled_back',
          detail: 'Technitium 16.0.0 failed its start-up check; the bundled version runs again.',
          log_tail: ['downloading the release archive'],
        }),
        check_error:
          'HTTP 403 fetching https://api.github.com/repos/TechnitiumSoftware/DnsServer/tags',
      }),
    );
    const user = userEvent.setup();
    renderPage(<DnsVersionSetting />);
    expect(await screen.findByText('Rolled back')).toBeInTheDocument();
    expect(
      screen.getByText(/failed its start-up check; the bundled version runs again\./),
    ).toBeInTheDocument();
    expect(screen.getByText(/The last check failed: HTTP 403/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Check for versions' }));
    await waitFor(() => {
      expect(writes).toEqual([['POST /dns/versions/check', {}]]);
    });
  });
});
