import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { UpdatesView, UpgradeJob } from '@/api/endpoints/updates';
import { noUpdates } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { UpdatesSetting } from './UpdatesSetting';

const available = (over: Partial<UpdatesView> = {}): UpdatesView => ({
  ...noUpdates,
  latest: {
    version: '2.0.1',
    published_at: '2026-12-20T15:00:00Z',
    notes: 'Fixes Crunchyroll.',
    url: 'https://github.com/J1nx888/OptiGate/releases/tag/v2.0.1',
    has_apk: true,
  },
  update_available: true,
  checked_at: '2026-12-20T16:00:00Z',
  ...over,
});

const job = (over: Partial<UpgradeJob>): UpgradeJob => ({
  request_id: 'b'.repeat(32),
  action: 'upgrade',
  from_version: '2.0.0',
  to_version: '2.0.1',
  phase: 'installing',
  detail: '',
  log_tail: [],
  started_at: null,
  updated_at: null,
  ...over,
});

function serve(value: UpdatesView) {
  server.use(http.get('/api/v1/updates', () => HttpResponse.json(value)));
}

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: code, params: {}, level: 'success' } });

describe('UpdatesSetting (internal #749)', () => {
  it('shows the version this box runs and that it is the newest', async () => {
    serve({ ...noUpdates, checked_at: '2026-12-20T16:00:00Z' });
    renderPage(<UpdatesSetting />);
    expect(await screen.findByText('Running OptiGate 2.0.0.')).toBeInTheDocument();
    expect(screen.getByText('This is the newest version.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Upgrade now' })).not.toBeInTheDocument();
  });

  it('offers a newer release with the app reminder, and asks for the password before upgrading', async () => {
    serve(available());
    let sent: unknown = null;
    server.use(
      http.post('/api/v1/updates/upgrade', async ({ request }) => {
        sent = await request.json();
        return notice('updates.upgrade_requested');
      }),
    );
    renderPage(<UpdatesSetting />);

    expect(await screen.findByText('OptiGate 2.0.1 is available.')).toBeInTheDocument();
    expect(screen.getByText(/new Android app too/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Release page on GitHub' })).toHaveAttribute(
      'href',
      'https://github.com/J1nx888/OptiGate/releases/tag/v2.0.1',
    );

    await userEvent.click(screen.getByRole('button', { name: 'Upgrade now' }));
    const dialog = await screen.findByRole('dialog', { name: 'Upgrade to OptiGate 2.0.1?' });
    await userEvent.type(within(dialog).getByLabelText(/Admin password/), 'secret-pass');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Upgrade to 2.0.1' }));

    await waitFor(() => {
      expect(sent).toEqual({ admin_password: 'secret-pass' });
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it('shows the running step and offers nothing else meanwhile', async () => {
    serve(available({ busy: true, job: job({ log_tail: ['Building dashboard'] }) }));
    renderPage(<UpdatesSetting />);
    expect(await screen.findByText('Installing')).toBeInTheDocument();
    expect(screen.getByText('Upgrade to OptiGate 2.0.1')).toBeInTheDocument();
    expect(screen.getByText(/picks it up again/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upgrade now' })).toBeDisabled();
  });

  it('offers Go back after a failed upgrade', async () => {
    serve({
      ...noUpdates,
      job: job({ phase: 'failed', detail: 'setup.sh stopped with an error (exit 1)' }),
      go_back: { to_version: '2.0.0', from_version: '2.0.1', taken_at: '2026-12-20T15:00:00Z' },
    });
    renderPage(<UpdatesSetting />);
    expect(await screen.findByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('setup.sh stopped with an error (exit 1)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Go back to 2.0.0' }));
    expect(
      await screen.findByRole('dialog', { name: 'Go back to OptiGate 2.0.0?' }),
    ).toBeInTheDocument();
  });

  it('says a development checkout is upgraded by hand', async () => {
    serve({ ...noUpdates, installed: { version: null, commit: 'c', repository: '' } });
    renderPage(<UpdatesSetting />);
    expect(await screen.findByText(/development checkout/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Check now' })).not.toBeInTheDocument();
  });

  it('says how to install the service when it is missing', async () => {
    serve({ ...noUpdates, service_installed: false, installed: null });
    renderPage(<UpdatesSetting />);
    expect(await screen.findByText(/run sudo .\/setup.sh once/)).toBeInTheDocument();
  });

  it('turns the daily check off', async () => {
    serve(noUpdates);
    let sent: unknown = null;
    server.use(
      http.put('/api/v1/updates/check', async ({ request }) => {
        sent = await request.json();
        return notice('updates.check_off');
      }),
    );
    renderPage(<UpdatesSetting />);
    await userEvent.click(await screen.findByRole('switch', { name: 'Check for new versions' }));
    await waitFor(() => {
      expect(sent).toEqual({ enabled: false });
    });
  });
});
