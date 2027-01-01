import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { ManagedAppItem, ManagedApps } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { ManagedAppsSection } from './ManagedApps';

const DECISIONS = '/api/v1/devices/1/managed/apps/decisions';
const SWITCH = '/api/v1/devices/1/managed/apps/approvals';

function app(over: Partial<ManagedAppItem> = {}): ManagedAppItem {
  return {
    package: 'com.example.game',
    label: 'A Game',
    preloaded: false,
    pausable: true,
    decision: null,
    review: false,
    first_seen_at: '2026-11-09T12:00:00Z',
    on_phone: true,
    ...over,
  };
}

function apps(over: Partial<ManagedApps> = {}): ManagedApps {
  return { person: { id: 3, name: 'Alex' }, on: true, apps: [], ...over };
}

const saved = () =>
  HttpResponse.json({
    notice: { code: 'managed.apps.decided', text: 'Saved.', params: {}, level: 'success' },
  });

const renderSection = (value: ManagedApps) =>
  renderPage(<ManagedAppsSection deviceId={1} apps={value} />);

describe('ManagedAppsSection', () => {
  it('asks for a person first', () => {
    renderSection(apps({ person: null }));

    expect(screen.getByText(/Assign this phone to a person/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /install approvals/ })).toBeNull();
  });

  const decisions = () => {
    const sent: { body: unknown } = { body: null };
    server.use(
      http.post(DECISIONS, async ({ request }) => {
        sent.body = await request.json();
        return saved();
      }),
    );
    return sent;
  };

  it('approves only the ticked app', async () => {
    const sent = decisions();
    renderSection(apps({ apps: [app(), app({ package: 'com.example.chat', label: 'Chat' })] }));

    const later = screen.getByRole('table', { name: 'Apps installed later, waiting for a parent' });
    await userEvent.click(within(later).getByRole('checkbox', { name: 'Chat' }));
    expect(screen.getByText('Ticked: Chat')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Approve 1 app' }));

    await waitFor(() => {
      expect(sent.body).toEqual({
        decisions: [{ package: 'com.example.chat', decision: 'approved' }],
      });
    });
  });

  it('ticks an app from anywhere on its row', async () => {
    renderSection(apps({ apps: [app()] }));

    await userEvent.click(screen.getByText('com.example.game'));

    expect(screen.getByRole('checkbox', { name: 'A Game' })).toBeChecked();
    expect(screen.getByRole('button', { name: 'Approve 1 app' })).toBeEnabled();
  });

  it('links each app to its Play Store page without ticking it', async () => {
    renderSection(apps({ apps: [app()] }));

    const link = screen.getByRole('link', { name: 'A Game' });
    expect(link).toHaveAttribute(
      'href',
      'https://play.google.com/store/apps/details?id=com.example.game',
    );
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    link.addEventListener('click', (e) => {
      e.preventDefault();
    });
    await userEvent.click(link);

    expect(screen.getByRole('checkbox', { name: 'A Game' })).not.toBeChecked();
  });

  it('decides nothing until an app is ticked', () => {
    renderSection(apps({ apps: [app()] }));

    expect(screen.getByText(/Tick the apps to decide on/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve 0 apps' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Not approved: 0 apps' })).toBeDisabled();
  });

  it('confirms before turning an app down', async () => {
    const sent = decisions();
    renderSection(apps({ apps: [app()] }));

    await userEvent.click(screen.getByRole('checkbox', { name: 'A Game' }));
    await userEvent.click(screen.getByRole('button', { name: 'Not approved: 1 app' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/uninstalled from every one of Alex's/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Not approved' }));

    await waitFor(() => {
      expect(sent.body).toEqual({
        decisions: [{ package: 'com.example.game', decision: 'not_approved' }],
      });
    });
  });

  it('groups a preloaded app apart and says it is hidden, not uninstalled', async () => {
    renderSection(apps({ apps: [app({ preloaded: true, label: 'Video' })] }));

    const preloaded = screen.getByRole('table', {
      name: 'Apps that came with the phone, waiting for a parent',
    });
    expect(within(preloaded).getByText('Came with the phone (1 app)')).toBeInTheDocument();
    await userEvent.click(within(preloaded).getByRole('checkbox', { name: 'Video' }));
    await userEvent.click(screen.getByRole('button', { name: 'Not approved: 1 app' }));

    expect(await screen.findByText(/hidden on every one of Alex's/)).toBeInTheDocument();
  });

  it('names every app before turning several down', async () => {
    const sent = decisions();
    renderSection(apps({ apps: [app(), app({ package: 'com.example.chat', label: 'Chat' })] }));

    await userEvent.click(
      screen.getByRole('checkbox', { name: 'Tick all: Installed later (2 apps)' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Not approved: 2 apps' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Turn down 2 apps?')).toBeInTheDocument();
    expect(within(dialog).getByText('A Game')).toBeInTheDocument();
    expect(within(dialog).getByText('Chat')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Not approved' }));

    await waitFor(() => {
      expect(sent.body).toEqual({
        decisions: [
          { package: 'com.example.game', decision: 'not_approved' },
          { package: 'com.example.chat', decision: 'not_approved' },
        ],
      });
    });
  });

  it('ticks a whole group at once and explains the review', async () => {
    const sent = decisions();
    const three = [
      app({ review: true }),
      app({ package: 'com.example.cam', label: 'Camera', preloaded: true, review: true }),
      app({ package: 'com.example.maps', label: 'Maps', preloaded: true, review: true }),
    ];
    renderSection(apps({ apps: three }));

    expect(screen.getByText(/setting up this phone/)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('checkbox', { name: 'Tick all: Came with the phone (2 apps)' }),
    );
    expect(screen.getByRole('checkbox', { name: 'A Game' })).not.toBeChecked();
    await userEvent.click(screen.getByRole('button', { name: 'Approve 2 apps' }));

    await waitFor(() => {
      expect(sent.body).toEqual({
        decisions: [
          { package: 'com.example.cam', decision: 'approved' },
          { package: 'com.example.maps', decision: 'approved' },
        ],
      });
    });
  });

  it('lists decided apps and lets a parent change one', async () => {
    let body: unknown = null;
    server.use(
      http.post(DECISIONS, async ({ request }) => {
        body = await request.json();
        return saved();
      }),
    );
    renderSection(apps({ apps: [app({ decision: 'not_approved' })] }));

    const decided = screen.getByRole('table', { name: "Alex's decided apps" });
    expect(within(decided).getByText('Not approved')).toBeInTheDocument();
    await userEvent.click(within(decided).getByRole('button', { name: 'Approve' }));

    await waitFor(() => {
      expect(body).toEqual({
        decisions: [{ package: 'com.example.game', decision: 'approved' }],
      });
    });
  });

  it('keeps an uninstalled app that was turned down where it can be approved', async () => {
    let body: unknown = null;
    server.use(
      http.post(DECISIONS, async ({ request }) => {
        body = await request.json();
        return saved();
      }),
    );
    renderSection(
      apps({ apps: [app({ decision: 'not_approved', on_phone: false, first_seen_at: null })] }),
    );

    const decided = screen.getByRole('table', { name: "Alex's decided apps" });
    expect(within(decided).getByText('Not on this phone')).toBeInTheDocument();
    await userEvent.click(within(decided).getByRole('button', { name: 'Approve' }));

    await waitFor(() => {
      expect(body).toEqual({
        decisions: [{ package: 'com.example.game', decision: 'approved' }],
      });
    });
  });

  it("lists apps Android won't pause as always allowed", () => {
    renderSection(
      apps({ apps: [app({ package: 'com.android.dialer', label: 'Phone', pausable: false })] }),
    );

    expect(screen.getByText(/Always allowed \(part of Android\): Phone/)).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: /waiting for a parent/ })).toBeNull();
  });

  it('confirms before turning approvals off', async () => {
    let body: unknown = null;
    server.use(
      http.put(SWITCH, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          notice: { code: 'managed.apps.off', text: 'Off.', params: {}, level: 'success' },
        });
      }),
    );
    renderSection(apps());

    await userEvent.click(screen.getByRole('button', { name: 'Turn off install approvals' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Turn off install approvals' }),
    );

    await waitFor(() => {
      expect(body).toEqual({ on: false });
    });
  });
});
