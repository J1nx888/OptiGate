import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyFinding } from '@/api/endpoints/awayFromHome';
import type { Home, WaitingApp } from '@/api/endpoints/home';
import type { UserDetail } from '@/api/endpoints/users';
import { listed, textAlert } from '@/pages/alerts/alertFixtures';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

const AT = '2026-10-01T12:00:00Z';

const app = (over: Partial<WaitingApp> = {}): WaitingApp => ({
  device_id: 7,
  user_id: 1,
  person: 'Alex',
  package: 'com.example.sketchbook',
  label: 'Sketchbook',
  preloaded: false,
  first_seen_at: AT,
  ...over,
});

const timeRequest = (over: object = {}) => ({
  id: 4,
  device_id: 7,
  user_id: 1,
  person: 'Alex',
  label: null,
  created_at: AT,
  ...over,
});

/** The page; returns the body of every write. */
function show(
  home: Partial<Home> = {},
  { alerts = [], ...over }: Partial<UserDetail> & { alerts?: SafetyFinding[] } = {},
) {
  const sent: [string, unknown][] = [];
  serveChild(detail(over), home);
  server.use(
    http.get('/api/v1/safety-alerts', () => HttpResponse.json({ alerts })),
    http.post('/api/v1/devices/*', async ({ request }) => {
      sent.push([new URL(request.url).pathname.replace('/api/v1', ''), await request.json()]);
      return notice('x', 'Done.');
    }),
    http.put('/api/v1/devices/*', async ({ request }) => {
      sent.push([new URL(request.url).pathname.replace('/api/v1', ''), await request.json()]);
      return notice('x', 'Done.');
    }),
  );
  renderPage(<UserDetailPage />, { path: '/users/1', pattern: '/users/:userId' });
  return sent;
}

describe('Today on a child page', () => {
  it('says so when nothing waits, and counts nothing on its tab', async () => {
    show({ apps: [app({ user_id: 2, person: 'Ben' })] }, { alerts: [listed({ user_id: 2 })] });

    expect(await screen.findByText('Nothing waits for you.')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Today', selected: true })).toBeInTheDocument();
    expect(screen.queryByText(/Sketchbook/)).not.toBeInTheDocument();
  });

  it('lists only what waits about this child: related alerts as one, apps and requests', async () => {
    show(
      { apps: [app()], time_requests: [timeRequest(), timeRequest({ id: 5, user_id: 2 })] },
      {
        alerts: [
          textAlert({ id: 1, user_id: 1, person: 'Alex' }),
          textAlert({ id: 2, user_id: 1, person: 'Alex' }),
          textAlert({ id: 3, user_id: 1, person: 'Alex', state: 'reviewed' }),
          textAlert({ id: 9, user_id: 2, person: 'Ben' }),
        ],
      },
    );

    const alerts = await screen.findByRole('list', { name: 'Alerts about Alex' });
    expect(within(alerts).getAllByRole('heading')).toHaveLength(1);
    expect(within(alerts).getByRole('heading')).toHaveTextContent('2 alerts with Riley');
    expect(within(alerts).getByRole('button', { name: 'Open' })).toBeInTheDocument();
    const requests = await screen.findByRole('list', { name: "Alex's requests" });
    expect(within(requests).getAllByRole('listitem')).toHaveLength(2);
    expect(within(requests).getByText('Wants the app Sketchbook')).toBeInTheDocument();
    expect(
      within(requests).getByText('Alex asks for more time on the whole phone'),
    ).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Today (3 waiting for you)' })).toBeInTheDocument();
  });

  it('allows an app at once', async () => {
    const sent = show({ apps: [app()] });

    await userEvent.click(await screen.findByRole('button', { name: 'Allow Sketchbook' }));

    await waitFor(() => {
      expect(sent.map(([, body]) => body)).toEqual([
        { decisions: [{ package: 'com.example.sketchbook', decision: 'approved' }] },
      ]);
    });
  });

  it('asks before it blocks one, saying what happens to it', async () => {
    const sent = show({ apps: [app()] });

    await userEvent.click(await screen.findByRole('button', { name: 'Block Sketchbook' }));
    const dialog = await screen.findByRole('dialog', { name: 'Turn down Sketchbook?' });
    expect(dialog).toHaveTextContent("uninstalled from every one of Alex's managed phones");
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Not approved' }));

    await waitFor(() => {
      expect(sent.map(([, body]) => body)).toEqual([
        { decisions: [{ package: 'com.example.sketchbook', decision: 'not_approved' }] },
      ]);
    });
  });

  it("shows a few of a new phone's many apps, then all", async () => {
    const apps = Array.from({ length: 8 }, (_, i) =>
      app({ package: `com.example.a${String(i)}`, label: `App ${String(i)}`, preloaded: true }),
    );
    show({ apps });

    expect(await screen.findByText('2 more apps wait')).toBeInTheDocument();
    expect(screen.queryByText('New on the phone: App 7')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all' }));

    expect(screen.getByText('New on the phone: App 7')).toBeInTheDocument();
    expect(screen.queryByText(/more apps wait/)).not.toBeInTheDocument();
  });

  it('gives more time as Home does', async () => {
    const sent = show({ time_requests: [timeRequest()] });

    await userEvent.click(await screen.findByRole('button', { name: '30 min' }));

    await waitFor(() => {
      expect(sent).toEqual([['/devices/7/managed/time-requests/4', { grant: true, minutes: 30 }]]);
    });
  });

  it('shows phone time and the apps used most', async () => {
    show(
      {},
      {
        now: {
          ...detail().now,
          phone_id: 7,
          today: { date: '2026-10-01', minutes: 120, used: 95, extra: 30, not_counting: [] },
          most_used: [
            { label: 'Messages', minutes: 40 },
            { label: 'Videos', minutes: 65 },
          ],
        },
      },
    );

    expect(await screen.findByText('Phone: 1 h 35 min of 2 h 30 min used today')).toBeVisible();
    expect(screen.getByText('Most used: Messages 40 min, Videos 1 h 5 min')).toBeInTheDocument();
  });

  it('says why there is no phone time', async () => {
    show();

    expect(await screen.findByText(/Alex has no phone with the OptiGate app/)).toBeInTheDocument();
  });
});
