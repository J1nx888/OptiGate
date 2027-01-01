import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import type { TwitchBroadcast, TwitchChannel, TwitchView } from './api';
import { BroadcastsPage } from './BroadcastsPage';
import { Channels } from './Channels';

const BASE = '/api/v1/integrations/twitch';

const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'OK', params: {}, level: 'success' } });

const CHANNEL: TwitchChannel = {
  channel_id: '111',
  login: 'speedy',
  display_name: 'Speedy',
  picture_url: null,
  access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
  live: null,
  label_exceptions: [],
  flags: null,
  alert: false,
  approved_broadcasts: 1,
};

function broadcast(over: Partial<TwitchBroadcast>): TwitchBroadcast {
  return {
    video_id: '201',
    channel_id: '111',
    channel_title: 'Speedy',
    title: 'Monday race',
    description: null,
    created_at: '2026-11-01T18:00:00Z',
    duration_s: 3723,
    thumbnail_url: null,
    url: 'https://www.twitch.tv/videos/201',
    approved: false,
    approved_at: null,
    approved_by: null,
    wont_play: false,
    category_known: false,
    categories: [],
    labels: [],
    ...over,
  };
}

const MONDAY = broadcast({ description: 'Sprint to the finish' });
const CASINO = broadcast({
  video_id: '202',
  title: 'Late night',
  category_known: true,
  categories: [{ id: '29452', name: 'Virtual Casino', blocked: true }],
  labels: ['Gambling'],
});
const APPROVED = broadcast({
  video_id: '203',
  title: 'Old race',
  approved: true,
  approved_at: '2026-10-30T12:00:00Z',
  wont_play: true,
  category_known: true,
  categories: [{ id: '509658', name: 'Just Chatting', blocked: false }],
});

/** Records each body sent to `POST path` and answers with a notice. */
function record(path: string, code: string) {
  const sent: unknown[] = [];
  server.use(
    http.post(`${BASE}${path}`, async ({ request }) => {
      sent.push(await request.json());
      return ok(code);
    }),
  );
  return sent;
}

const VIEW = {
  channels: [CHANNEL],
  labels: [{ id: 'Gambling', name: 'Gambling' }],
  people: [],
} as unknown as TwitchView;

/** Opens Speedy's past broadcasts from its row. */
async function openBroadcasts() {
  renderPage(<Channels view={VIEW} />);
  await userEvent.click(screen.getByRole('button', { name: 'Change: Speedy' }));
  await userEvent.click(screen.getByRole('button', { name: /Past broadcasts of Speedy/ }));
  return screen.findByRole('dialog', { name: 'Past broadcasts of Speedy' });
}

describe('a channel’s past broadcasts', () => {
  it('asks Twitch on opening, warns of a blocked category and approves after confirming', async () => {
    const refreshed = record('/broadcasts/refresh', 'twitch.broadcasts.refreshed');
    const approved = record('/broadcasts/approvals', 'twitch.broadcasts.approved');
    server.use(
      http.get(`${BASE}/channels/111/broadcasts`, () =>
        HttpResponse.json({ broadcasts: [MONDAY, CASINO, APPROVED], read_at: null }),
      ),
    );
    const dialog = await openBroadcasts();
    await waitFor(() => {
      expect(refreshed).toEqual([{ channel_id: '111' }]);
    });
    expect(await within(dialog).findByRole('link', { name: 'Monday race' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/videos/201',
    );
    expect(within(dialog).getByText('Showed Virtual Casino, a blocked category')).toBeVisible();
    expect(within(dialog).getByText('Marked: Gambling')).toBeVisible();
    expect(within(dialog).getByText('Sprint to the finish')).toBeVisible();
    expect(within(dialog).getByText('Category not known')).toBeVisible();
    expect(within(dialog).getByText('Seen in: Just Chatting')).toBeVisible();
    expect(within(dialog).getByText(/Wouldn't play on the Watch page/)).toBeVisible();
    expect(within(dialog).getAllByText('1:02:03', { selector: 'td' })).toHaveLength(3);

    const approve = within(dialog).getByRole('button', { name: 'Approve selected' });
    expect(approve).toBeDisabled();
    await userEvent.click(
      within(within(dialog).getByRole('row', { name: /Monday race/ })).getByRole('checkbox'),
    );
    await userEvent.click(
      within(within(dialog).getByRole('row', { name: /Late night/ })).getByRole('checkbox'),
    );
    expect(within(dialog).getByText('2 ticked')).toBeVisible();
    await userEvent.click(approve);
    const confirm = await screen.findByRole('dialog', {
      name: 'Approve despite a blocked category?',
    });
    expect(within(confirm).getByText('Late night: Virtual Casino')).toBeVisible();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Approve anyway' }));
    await waitFor(() => {
      expect(approved).toEqual([{ video_ids: ['201', '202'], confirm_blocked: true }]);
    });
  });

  it('removes approvals of the ticked approved ones only', async () => {
    record('/broadcasts/refresh', 'twitch.broadcasts.refreshed');
    const removed = record('/broadcasts/approvals/remove', 'twitch.broadcasts.unapproved');
    server.use(
      http.get(`${BASE}/channels/111/broadcasts`, () =>
        HttpResponse.json({ broadcasts: [MONDAY, APPROVED], read_at: null }),
      ),
    );
    const dialog = await openBroadcasts();
    const remove = await within(dialog).findByRole('button', { name: 'Remove approval' });
    await userEvent.click(
      within(within(dialog).getByRole('row', { name: /Monday race/ })).getByRole('checkbox'),
    );
    expect(remove).toBeDisabled();
    await userEvent.click(
      within(within(dialog).getByRole('row', { name: /Old race/ })).getByRole('checkbox'),
    );
    await userEvent.click(remove);
    const question = await screen.findByText(
      'Remove the approval of 1 past broadcast? It stops playing right away.',
    );
    const confirm = question.closest<HTMLElement>('[role="dialog"]');
    if (!confirm) throw new Error('no confirm dialog');
    await userEvent.click(within(confirm).getByRole('button', { name: 'Remove approval' }));
    await waitFor(() => {
      expect(removed).toEqual([{ video_ids: ['203'] }]);
    });
  });
});

describe('BroadcastsPage', () => {
  it('opens on the last 30 days, filters, refreshes and approves everything ticked', async () => {
    const asked: string[] = [];
    server.use(
      http.get(BASE, () => HttpResponse.json(VIEW)),
      http.get(`${BASE}/broadcasts`, ({ request }) => {
        asked.push(new URL(request.url).search);
        return HttpResponse.json({
          broadcasts: [
            MONDAY,
            broadcast({ video_id: '301', title: 'Baking', channel_title: 'Oven' }),
          ],
          channels: [
            { channel_id: '222', display_name: 'Oven' },
            { channel_id: '111', display_name: 'Speedy' },
          ],
          read_at: '2026-11-02T10:00:00Z',
        });
      }),
    );
    const refreshed = record('/broadcasts/refresh', 'twitch.broadcasts.refreshed');
    const approved = record('/broadcasts/approvals', 'twitch.broadcasts.approved');
    renderPage(<BroadcastsPage />, { path: '/integrations/twitch/broadcasts' });
    expect(
      await screen.findByRole('heading', { name: 'Past broadcasts not approved yet (2)' }),
    ).toBeVisible();
    expect(asked).toEqual(['?days=30']);
    expect(screen.getByText(/Last read from Twitch:/)).toBeVisible();
    expect(screen.getByRole('cell', { name: 'Oven' })).toBeVisible();

    await userEvent.click(screen.getByRole('combobox', { name: 'Age' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Everything' }));
    await userEvent.click(screen.getByRole('combobox', { name: 'Channel' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Speedy' }));
    await waitFor(() => {
      expect(asked).toContain('?channel_id=111&days=all');
    });
    expect(asked).toContain('?days=all');

    await userEvent.click(screen.getByRole('button', { name: 'Refresh now' }));
    await waitFor(() => {
      expect(refreshed).toEqual([{ channel_id: '' }]);
    });

    const table = screen.getByRole('table', { name: 'Past broadcasts' });
    await userEvent.click(within(table).getByRole('checkbox', { name: 'Select all' }));
    await userEvent.click(screen.getByRole('button', { name: 'Approve selected' }));
    await waitFor(() => {
      expect(approved).toEqual([{ video_ids: ['201', '301'], confirm_blocked: false }]);
    });
  });

  it('says when nothing is waiting or nothing was read yet', async () => {
    server.use(
      http.get(BASE, () => HttpResponse.json(VIEW)),
      http.get(`${BASE}/broadcasts`, () =>
        HttpResponse.json({ broadcasts: [], channels: [], read_at: null }),
      ),
    );
    renderPage(<BroadcastsPage />);
    expect(await screen.findByText('Nothing waiting.')).toBeVisible();
    expect(screen.getByText('Not read from Twitch yet.')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Back to Twitch' })).toHaveAttribute(
      'href',
      '/integrations/twitch',
    );
  });
});
