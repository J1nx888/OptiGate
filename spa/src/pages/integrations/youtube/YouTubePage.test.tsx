import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type {
  YouTubeChannel,
  YouTubePerson,
  YouTubeRequest,
  YouTubeUsage,
  YouTubeVideo,
  YouTubeView,
} from '@/api/endpoints/youtube';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import type { IntegrationTab } from '../layout/tabs';
import { YouTubePage } from './YouTubePage';

const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'OK', params: {}, level: 'success' } });

const ALEX: YouTubePerson = {
  id: 1,
  display_name: 'Alex',
  enabled: false,
  include_shorts: false,
  search_enabled: false,
  search_daily_limit: 10,
  searches_today: 0,
  search_bonus_today: 0,
  devices: [{ id: 5, label: 'Tablet', bump_eligible: true }],
};

const REQUEST: YouTubeRequest = {
  id: 9,
  kind: 'video',
  target_id: 'dQw4w9WgXcQ',
  title: 'Robots',
  channel_id: 'UC1',
  channel_title: 'Other',
  thumbnail_url: null,
  status: 'pending',
  parent_note: null,
  created_at: '2026-10-02T20:00:00Z',
  decided_at: null,
  requester: { user_id: 1, device_id: null, name: 'Alex' },
  live_state: null,
  live_starts_at: null,
  expired: false,
};

function view(over: Partial<YouTubeView> = {}): YouTubeView {
  return {
    enabled: true,
    api_key_set: true,
    key_check: { worked: true, at: '2026-10-02T19:00:00Z' },
    watch_url: 'https://optigate.home/watch',
    settings: {
      quota_daily_limit: 10000,
      search_quota_daily: 100,
      sync_interval_hours: 3,
      search_retention_days: 5,
      channel_video_limit: 5000,
    },
    setting_limits: {
      quota_daily_limit: { min: 100, max: 1000000 },
      search_quota_daily: { min: 1, max: 100000 },
      sync_interval_hours: { min: 1, max: 24 },
      search_retention_days: { min: 1, max: 30 },
      channel_video_limit: { min: 200, max: 20000 },
    },
    people: [ALEX],
    categories: [],
    channels: [],
    videos: [],
    unwatched: [],
    blocked: [],
    requests: [REQUEST],
    sync: { last_sync_at: null, last_error: null },
    required_domains: [],
    ...over,
  };
}

const usage: YouTubeUsage = {
  quota_day: '2026-10-02',
  units_used: 300,
  daily_limit: 10000,
  percent: 3,
  searches_used: 3,
  search_limit: 100,
  search_exhausted: false,
  exhausted: false,
  next_reset_at: '2026-10-03T07:00:00Z',
  by_purpose: { search: 3, sync: 300, approval: 0, resolve: 0 },
  history: [{ day: '2026-10-02', search: 3, sync: 300, approval: 0, resolve: 0 }],
  last_error: null,
};

function serve(body: YouTubeView) {
  server.use(
    http.get('/api/v1/integrations/youtube', () => HttpResponse.json(body)),
    http.get('/api/v1/integrations/youtube/usage', () => HttpResponse.json(usage)),
  );
}

const NOBODY = { is_global: false, user_ids: [], group_ids: [], device_ids: [] };
const ALL = { ...NOBODY, is_global: true };

function channel(over: Partial<YouTubeChannel> = {}): YouTubeChannel {
  return {
    channel_id: 'UC1',
    title: 'Blender',
    handle: '@blender',
    thumbnail_url: null,
    video_count: 3,
    last_synced_at: null,
    sync_error: null,
    include_shorts: false,
    include_videos: true,
    include_live: false,
    live_access: NOBODY,
    older_videos: 'loading',
    access: ALL,
    ...over,
  };
}

function video(id: string, title: string, channelTitle: string): YouTubeVideo {
  return {
    video_id: id,
    title,
    channel_title: channelTitle,
    thumbnail_url: null,
    is_short: 0,
    embeddable: true,
    access: ALL,
  };
}

const show = (tab: IntegrationTab) =>
  renderPage(<YouTubePage />, { path: `/integrations/youtube?tab=${tab}`, pattern: '*' });

const click = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }));

/** What a parent answers when asked first. */
async function agree(label = 'Agree') {
  const dialog = await screen.findByRole('dialog');
  await userEvent.click(within(dialog).getByRole('button', { name: label }));
}

describe('YouTubePage', () => {
  it('opens on Setup while it is off, and turns on after the admin agrees', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/enabled', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.enable.on');
      }),
    );
    serve(view({ enabled: false, people: [{ ...ALEX, enabled: true }] }));
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('tab', { name: 'Setup' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(
      screen.getByText('Off. When on, only channels and videos you approve play.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/YouTube Kids is never changed by this integration/),
    ).toBeInTheDocument();
    await click('Turn on YouTube approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn on YouTube integration?' });
    expect(within(dialog).getByText(/Nobody is signed out of YouTube/)).toBeInTheDocument();
    expect(within(dialog).getByText(/1 person was switched on before/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await agree();
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('says who is on again while it is off, and offers no switch that would fail', async () => {
    serve(
      view({
        enabled: false,
        people: [
          { ...ALEX, enabled: true },
          { ...ALEX, id: 2, display_name: 'Sam' },
        ],
      }),
    );
    show('children');
    expect(
      await screen.findByText('On again when you turn the integration on.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Off. To choose this child, turn the integration on first.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Turn on for/ })).not.toBeInTheDocument();
  });

  it.each([
    ['video', REQUEST],
    ['channel', { ...REQUEST, kind: 'channel' as const, target_id: 'UC1', title: 'Robot Lab' }],
  ])('says who approving a %s is for', async (_, request) => {
    serve(view({ requests: [request] }));
    renderPage(<YouTubePage />);
    expect(
      await screen.findByText(
        /Approving it allows it for Alex only; you can add others afterwards\./,
      ),
    ).toBeInTheDocument();
  });

  it('opens on what waits, and stays there once the last is answered', async () => {
    let requests = [REQUEST];
    server.use(
      http.post('/api/v1/integrations/youtube/requests/:id/decision', () => {
        requests = [];
        return ok('youtube.request.approved');
      }),
      http.get('/api/v1/integrations/youtube', () => HttpResponse.json(view({ requests }))),
    );
    renderPage(<YouTubePage />);
    await click('Approve video');
    expect(await screen.findByText('Nothing is waiting.')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Waiting' })).toHaveAttribute('aria-selected', 'true');
  });

  it('opens on what is approved when nothing waits', async () => {
    serve(view({ requests: [] }));
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('tab', { name: 'Channels and videos' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(screen.getByText('Nothing approved yet.')).toBeInTheDocument();
    expect(screen.getByText('On. Only channels and videos you approve.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '← All integrations' })).toHaveAttribute(
      'href',
      '/integrations',
    );
  });

  it('is not turned on when the admin cancels', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/enabled', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.enable.on');
      }),
    );
    serve(view({ enabled: false }));
    renderPage(<YouTubePage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn on YouTube approvals' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([]);
  });

  it('cannot be turned on before a key is saved', async () => {
    serve(view({ enabled: false, api_key_set: false }));
    renderPage(<YouTubePage />);
    expect(await screen.findByText(/needs a free key from Google Cloud/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Turn on YouTube approvals' })).toBeDisabled();
    await click('Change: Google key');
    expect(screen.getByRole('link', { name: 'How to get the key' })).toHaveAttribute(
      'href',
      '/integrations/youtube/api-key',
    );
  });

  it('says what it does and does not change, and turns off after a confirmation', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/enabled', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.enable.off');
      }),
    );
    serve(view());
    show('setup');
    await click('Read');
    expect(screen.getByText(/YouTube Kids is never changed/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'https://optigate.home/watch' })).toBeInTheDocument();
    await click('Turn off YouTube approvals');
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/approvals and who was switched on are kept/),
    ).toBeInTheDocument();
    // The gap: turning it off signs nobody out.
    expect(within(dialog).getByText(/including videos you have not approved/)).toBeInTheDocument();
    await agree();
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false }]);
    });
  });

  it('switches a child on with their options', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    serve(view());
    show('children');
    expect(await screen.findByText('Off. YouTube follows the usual rules.')).toBeInTheDocument();
    await click('Turn on for Alex');
    const dialog = await screen.findByRole('dialog', {
      name: 'Switch YouTube integration on for Alex?',
    });
    expect(
      within(dialog).getByText(/youtube.com and YouTube Music are blocked for Alex/),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);
    await agree();
    await waitFor(() => {
      expect(sent).toEqual([
        { enabled: true, include_shorts: false, search_enabled: false, search_daily_limit: 10 },
      ]);
    });
  });

  it('allows a child Shorts behind Change', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    serve(view({ people: [{ ...ALEX, enabled: true }] }));
    show('children');
    expect(await screen.findByText('On. No Shorts. No search.')).toBeInTheDocument();
    await click('Change: Alex');
    await userEvent.click(screen.getByRole('checkbox', { name: /^Include Shorts for Alex/ }));
    await waitFor(() => {
      expect(sent).toEqual([
        { enabled: true, include_shorts: true, search_enabled: false, search_daily_limit: 10 },
      ]);
    });
  });

  it('a cleared searches-per-day field keeps what is saved, not 0 (internal #463)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    serve(view({ people: [{ ...ALEX, enabled: true, search_enabled: true }] }));
    show('children');
    await click('Change: Alex');
    const perDay = screen.getByLabelText('Searches a day');
    await userEvent.clear(perDay);
    await userEvent.tab();

    expect(perDay).toHaveValue(10);
    expect(sent).toEqual([]);
  });

  it('shows a searches-per-day number changed elsewhere, and never saves the old one back', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    const person = { ...ALEX, enabled: true, search_enabled: true };
    serve(view({ people: [person] }));
    const { queryClient } = show('children');
    await click('Change: Alex');
    expect(screen.getByLabelText('Searches a day')).toHaveValue(10);

    serve(view({ people: [{ ...person, search_daily_limit: 3 }] }));
    await queryClient.invalidateQueries();
    await screen.findByText(/3 searches a day/);

    expect(screen.getByLabelText('Searches a day')).toHaveValue(3);
    await userEvent.click(screen.getByLabelText('Searches a day'));
    await userEvent.tab();
    expect(sent).toEqual([]);
  });

  it('says so when none of the child’s devices can play the Watch page', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    serve(
      view({
        people: [
          {
            ...ALEX,
            devices: [
              { id: 5, label: 'Tablet', bump_eligible: false },
              { id: 6, label: 'Laptop', bump_eligible: false },
            ],
          },
        ],
      }),
    );
    show('children');
    await click('Turn on for Alex');
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/None of Alex's 2 devices has "Single pages and shows" on/),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toHaveLength(1);
    });
  });

  it('names the devices that will not work for a switched-on child', async () => {
    serve(
      view({
        people: [
          {
            ...ALEX,
            enabled: true,
            devices: [
              { id: 5, label: 'Tablet', bump_eligible: true },
              { id: 6, label: 'Laptop', bump_eligible: false },
            ],
          },
        ],
      }),
    );
    show('children');
    expect(await screen.findByText(/1 of 2 devices is not ready/)).toBeInTheDocument();
    await click(/^See why/);
    const dialog = await screen.findByRole('dialog', { name: 'Why devices of Alex are not ready' });
    expect(within(dialog).getByRole('link', { name: 'Laptop' })).toHaveAttribute(
      'href',
      '/devices/6',
    );
    expect(within(dialog).queryByText('Tablet')).not.toBeInTheDocument();
  });

  it('gives a child more searches for today', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/people/:id/search-bonus', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.search_bonus.added');
      }),
    );
    serve(
      view({
        people: [
          {
            ...ALEX,
            enabled: true,
            search_enabled: true,
            searches_today: 10,
            search_bonus_today: 2,
          },
        ],
      }),
    );
    show('children');
    expect(
      await screen.findByText('On. No Shorts. 10 searches a day, 10 used. 2 more today.'),
    ).toBeInTheDocument();
    await click(/^More today/);
    const dialog = await screen.findByRole('dialog', { name: 'Give Alex more searches today?' });
    expect(within(dialog).getByText(/10 of 12 used so far today/)).toBeInTheDocument();
    const field = within(dialog).getByLabelText('How many more');
    expect(field).toHaveValue(10);
    await userEvent.clear(field);
    expect(within(dialog).getByRole('button', { name: 'Give searches' })).toBeDisabled();
    await userEvent.type(field, '5');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Give searches' }));
    await waitFor(() => {
      expect(sent).toEqual([{ extra: 5 }]);
    });
  });

  it('says on a request when it, or its channel, was declined before', async () => {
    const base = view();
    const decline = {
      name: 'Alex',
      same_requester: true,
      count: 2,
      last_declined_at: '2026-10-03T18:00:00Z',
      note: 'Too scary',
      automatic: false,
    };
    serve({
      ...base,
      requests: base.requests.map((request) => ({
        ...request,
        previous: {
          item: [decline],
          channel: [
            {
              ...decline,
              name: 'Sam',
              same_requester: false,
              count: 1,
              note: null,
              automatic: true,
            },
          ],
        },
      })),
    });
    renderPage(<YouTubePage />);

    expect(await screen.findByText('Declined before (3 times in the last month)')).toBeVisible();
    expect(screen.getByText(/For Alex, who is asking again: 2 times, last on/)).toBeVisible();
    expect(screen.getByText(/Note: Too scary/)).toBeVisible();
    expect(screen.getByText(/Its channel, for Sam: once, last on/)).toBeVisible();
    expect(screen.getByText(/declined automatically when it was blocked/)).toBeVisible();
  });

  it('shows no "declined before" mark on a first request', async () => {
    serve(view());
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('link', { name: 'Robots' })).toBeVisible();
    expect(screen.queryByText(/Declined before/)).not.toBeInTheDocument();
  });

  it('changes what a channel shows and who its live streams are on for', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/channels/:id/content', async ({ request, params }) => {
        sent.push([params.id, await request.json()]);
        return ok('youtube.channel.content_shorts');
      }),
      http.put('/api/v1/integrations/youtube/channels/:id/live', async ({ request, params }) => {
        sent.push([params.id, await request.json()]);
        return ok('youtube.channel.live_on');
      }),
    );
    serve(view({ channels: [channel()] }));
    show('approved');
    expect(
      await screen.findByText('Channel. For everyone. Videos, no Shorts. Live streams off.'),
    ).toBeInTheDocument();
    await click('Change: Blender');
    const choice = screen.getByLabelText('What Blender shows');
    expect(choice).toHaveValue('videos');
    expect(screen.getByText(/Loading older videos/)).toBeInTheDocument();
    await userEvent.selectOptions(choice, 'Shorts only');
    await waitFor(() => {
      expect(sent).toEqual([['UC1', { content: 'shorts' }]]);
    });

    // Live streams have their own list of who (internal #310).
    await click('Change: who live streams from Blender are on for');
    expect(screen.getByText(/Only people who also have the channel/)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Everyone'));
    await click('Save');
    await waitFor(() => {
      expect(sent.at(-1)).toEqual(['UC1', { access: ALL }]);
    });
  });

  it('names who a channel is for, and changes it', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/channels/:id/access', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.access.saved');
      }),
    );
    server.use(
      http.get('/api/v1/lookups/entities', () =>
        HttpResponse.json({
          users: [
            { id: 1, label: 'Ava', username: 'ava' },
            { id: 2, label: 'Ben', username: 'ben' },
          ],
          groups: [],
          devices: [{ id: 9, label: 'Living room TV', mac_address: '' }],
        }),
      ),
    );
    serve(
      view({
        channels: [
          channel({
            access: { ...NOBODY, user_ids: [1], device_ids: [9] },
            include_live: true,
            live_access: { ...NOBODY, user_ids: [1] },
            sync_error: 'Google did not answer.',
          }),
        ],
      }),
    );
    show('approved');
    expect(
      await screen.findByText(
        'Channel. For Ava and Living room TV. Videos, no Shorts. ' +
          'Live streams on for Ava. The last update failed.',
      ),
    ).toBeInTheDocument();
    await click('Change: Blender');
    expect(screen.getByText(/Google did not answer\./)).toBeInTheDocument();
    await click('Change: who Blender is for');
    await userEvent.click(screen.getByLabelText('Everyone'));
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([
        { access: { is_global: true, user_ids: [1], group_ids: [], device_ids: [9] } },
      ]);
    });
  });

  it('removes and blocks an approved video from its row, after asking', async () => {
    const sent: unknown[] = [];
    server.use(
      http.delete('/api/v1/integrations/youtube/videos/:id', ({ params }) => {
        sent.push(['removed', params.id]);
        return ok('youtube.video.removed');
      }),
      http.post('/api/v1/integrations/youtube/blocked', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.blocked.video_added');
      }),
    );
    serve(view({ videos: [video('aqz-KE-bpKQ', 'Knots', 'Rope Club')] }));
    show('approved');
    expect(await screen.findByText('One video from Rope Club. For everyone.')).toBeInTheDocument();
    await click('Change: Knots');
    await click('Remove Knots');
    await agree('Remove');
    await waitFor(() => {
      expect(sent).toEqual([['removed', 'aqz-KE-bpKQ']]);
    });
    await click('Block Knots for everyone');
    await agree('Block');
    await waitFor(() => {
      expect(sent.at(-1)).toEqual({ kind: 'video', target: 'aqz-KE-bpKQ' });
    });
  });

  it('answers a live stream request with this stream, or all live streams for the asker or everyone', async () => {
    // internal #310.
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/requests/:id/decision', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.request.approved');
      }),
    );
    const stream = {
      ...REQUEST,
      target_id: 'liveAAAAAAA',
      title: 'Launch day',
      channel_title: 'Space Kids',
      live_state: 'live' as const,
      live_starts_at: '2026-10-24T19:00:00Z',
    };
    serve(view({ requests: [stream] }));
    renderPage(<YouTubePage />);

    expect(await screen.findByText('Live now')).toBeInTheDocument();
    const allow = () => click('Allow');
    expect(screen.queryByRole('button', { name: 'Approve channel' })).not.toBeInTheDocument();
    expect(screen.getByText(/Alex can watch this one/)).toBeInTheDocument();
    await allow();
    await waitFor(() => {
      expect(sent.at(-1)).toEqual({ action: 'approve_video', note: '' });
    });

    await click('More about Launch day');
    expect(screen.getByLabelText('Allow this stream')).toBeChecked();
    await userEvent.click(screen.getByLabelText('Allow live streams from Space Kids'));
    expect(
      screen.getByText(/Turns live streams on for Alex only. Nobody else is affected./),
    ).toBeInTheDocument();
    await allow();
    await waitFor(() => {
      expect(sent.at(-1)).toEqual({ action: 'approve_live', note: '' });
    });

    await userEvent.click(screen.getByRole('combobox', { name: 'For' }));
    await userEvent.click(
      await screen.findByRole('option', { name: 'Everyone who has the channel' }),
    );
    await allow();
    await waitFor(() => {
      expect(sent.at(-1)).toEqual({
        action: 'approve_live',
        note: '',
        access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
      });
    });
  });

  it('a request for all live streams offers only the channel answer and blocks the channel', async () => {
    const all = {
      ...REQUEST,
      kind: 'live' as const,
      target_id: 'UC1',
      title: 'Space Kids',
      channel_id: 'UC1',
      channel_title: 'Space Kids',
    };
    serve(view({ requests: [all] }));
    renderPage(<YouTubePage />);

    expect(await screen.findByText(/All live streams from the channel/)).toBeInTheDocument();
    await click('More about Space Kids');
    expect(screen.queryByLabelText('Allow this stream')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Allow live streams from Space Kids')).toBeChecked();
    expect(screen.getByRole('button', { name: 'Block channel' })).toBeInTheDocument();
  });

  it('shows no "nobody is watching" card when there is nothing to decide', async () => {
    serve(view());
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('heading', { name: 'Waiting for you' })).toBeInTheDocument();
    expect(screen.queryByText(/Nobody is watching/)).not.toBeInTheDocument();
  });

  it('lists approvals nobody is watching, keeps one and removes another', async () => {
    const kept: unknown[] = [];
    const removed: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/unwatched/keep', async ({ request }) => {
        kept.push(await request.json());
        return ok('youtube.unwatched.kept');
      }),
      http.post('/api/v1/integrations/youtube/approvals/remove', async ({ request }) => {
        removed.push(await request.json());
        return ok('youtube.approvals.removed');
      }),
    );
    serve(
      view({
        // Nothing asked for: these alone open the page on Waiting.
        requests: [],
        unwatched: [
          {
            kind: 'channel',
            target_id: 'UC9',
            title: 'Toy unboxing',
            channel_id: null,
            channel_title: null,
            since: '2026-10-01T10:00:00Z',
            days: 2,
            reminder: false,
            removed_by: ['Alex', 'Sam'],
          },
          {
            kind: 'video',
            target_id: 'dQw4w9WgXcQ',
            title: 'Redstone basics',
            channel_id: 'UC1',
            channel_title: 'Blocks',
            since: '2026-09-01T10:00:00Z',
            days: 32,
            reminder: true,
            removed_by: [],
          },
        ],
      }),
    );
    renderPage(<YouTubePage />);
    expect(
      await screen.findByRole('heading', { name: 'Nobody is watching these (2)' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Toy unboxing' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/channel/UC9',
    );
    expect(
      screen.getByText('Channel. Removed by Alex, Sam. Nobody has had it for 2 days.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'Video from Blocks. Approved for nobody who is switched on. ' +
          'You kept this, and still nobody has had it for 32 days.',
      ),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Keep Toy unboxing' }));
    await waitFor(() => {
      expect(kept).toEqual([{ kind: 'channel', target_id: 'UC9' }]);
    });
    await userEvent.click(
      screen.getByRole('button', { name: 'Remove the approval for Redstone basics' }),
    );
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove approval' }));
    await waitFor(() => {
      expect(removed).toEqual([{ video_ids: ['dQw4w9WgXcQ'] }]);
    });
  });

  it('approves a pasted channel as Shorts only, and a requested channel the same way', async () => {
    const added: unknown[] = [];
    const decided: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/channels', async ({ request }) => {
        added.push(await request.json());
        return ok('youtube.channel.approved');
      }),
      http.post('/api/v1/integrations/youtube/requests/:id/decision', async ({ request }) => {
        decided.push(await request.json());
        return ok('youtube.channel.approved');
      }),
    );
    serve(view());
    renderPage(<YouTubePage />);

    await click('Add a channel or video');
    const form = await screen.findByRole('form', { name: 'Add a channel or video' });
    await userEvent.type(within(form).getByLabelText(/Channel link, @handle or ID/), '@shorts');
    await userEvent.selectOptions(within(form).getByLabelText('This channel shows'), 'Shorts only');
    await userEvent.click(within(form).getByLabelText(/Everyone/));
    await userEvent.click(within(form).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(added).toHaveLength(1);
    });
    expect(added[0]).toMatchObject({ channel: '@shorts', content: 'shorts' });
    // The form closes once it has added it.
    await waitFor(() => {
      expect(form).not.toBeInTheDocument();
    });
    await click('More about Robots');

    await userEvent.selectOptions(
      screen.getByLabelText('If you approve the channel, it shows'),
      'Videos and Shorts',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Approve channel' }));
    await waitFor(() => {
      expect(decided).toEqual([{ action: 'approve_channel', note: '', content: 'both' }]);
    });
  });

  it('blocks a pasted channel, lists what is blocked and unblocks it', async () => {
    const sent: unknown[] = [];
    const unblocked: string[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/blocked', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.blocked.channel_added');
      }),
      http.delete('/api/v1/integrations/youtube/blocked/:kind/:id', ({ params }) => {
        unblocked.push(`${String(params.kind)}:${String(params.id)}`);
        return ok('youtube.blocked.removed');
      }),
    );
    serve(
      view({
        blocked: [
          {
            kind: 'video',
            target_id: 'dQw4w9WgXcQ',
            title: 'Scary clip',
            channel_id: 'UC7',
            channel_title: 'Spooky',
            created_at: '2026-10-03T10:00:00Z',
          },
        ],
      }),
    );
    show('approved');
    expect(
      await screen.findByRole('button', { name: 'Blocked for everyone, 1' }),
    ).toBeInTheDocument();
    await click('Blocked for everyone, 1');
    expect(screen.getByRole('link', { name: 'Scary clip' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    );
    // Blocking is done from the same form as approving, after a confirmation.
    await click('Add a channel or video');
    const form = await screen.findByRole('form', { name: 'Add a channel or video' });
    await userEvent.click(within(form).getByRole('button', { name: 'Block for everyone' }));
    expect(within(form).getByText('Paste a link first')).toBeInTheDocument();
    await userEvent.type(within(form).getByLabelText(/Channel link, @handle or ID/), '@toys');
    await userEvent.click(within(form).getByRole('button', { name: 'Block for everyone' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Block @toys for everyone\?/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Block for everyone' }));
    await waitFor(() => {
      expect(sent).toEqual([{ kind: 'channel', target: '@toys' }]);
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Unblock Scary clip' }));
    await waitFor(() => {
      expect(unblocked).toEqual(['video:dQw4w9WgXcQ']);
    });
  });

  it('finds an approved channel or video as you type', async () => {
    serve(
      view({
        channels: [channel(), channel({ channel_id: 'UC2', title: 'Lego builds', handle: null })],
        videos: [
          video('aqz-KE-bpKQ', 'Big Buck Bunny', 'Blender'),
          video('dQw4w9WgXcQ', 'Train set', 'Lego builds'),
        ],
      }),
    );
    show('approved');
    const approved = await screen.findByRole('list', { name: 'Approved' });
    // Each opens on YouTube (internal #228).
    expect(await within(approved).findByRole('link', { name: 'Blender' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/channel/UC1',
    );
    expect(within(approved).getByRole('link', { name: 'Big Buck Bunny' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/watch?v=aqz-KE-bpKQ',
    );
    // A video is found by its channel's name too.
    await userEvent.type(screen.getByRole('searchbox', { name: 'Find' }), 'lego');
    expect(
      within(approved)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual(['Lego builds', 'Train set']);
    await userEvent.type(screen.getByRole('searchbox', { name: 'Find' }), ' zzz');
    expect(await screen.findByText('Nothing matches that.')).toBeInTheDocument();
  });

  it('removes the ticked approvals after a confirmation', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/approvals/remove', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.approvals.removed');
      }),
    );
    serve(
      view({
        channels: [channel(), channel({ channel_id: 'UC2', title: 'Lego builds' })],
        videos: [video('aqz-KE-bpKQ', 'Big Buck Bunny', 'Blender')],
      }),
    );
    show('approved');
    await click('Select several');
    expect(screen.getByRole('button', { name: 'Remove selected' })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select Blender' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select Big Buck Bunny' }));
    expect(screen.getByText('2 selected')).toBeInTheDocument();
    await click('Remove selected');
    expect(await screen.findByText(/^Remove 2 approvals\?/)).toBeInTheDocument();
    await agree('Remove');
    await waitFor(() => {
      expect(sent).toEqual([{ channel_ids: ['UC1'], video_ids: ['aqz-KE-bpKQ'] }]);
    });
    expect(await screen.findByText('0 selected')).toBeInTheDocument();
  });

  it('selects no more than the rows on the page', async () => {
    serve(
      view({
        channels: Array.from({ length: 60 }, (_, n) =>
          channel({ channel_id: `UC${String(n)}`, title: `Channel ${String(n)}` }),
        ),
      }),
    );
    show('approved');
    await click('Select several');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all shown' }));
    expect(screen.getByText('50 selected')).toBeInTheDocument();
    expect(screen.getByText('50 of 60 shown')).toBeInTheDocument();
    await click('Show more');
    expect(screen.getByText('50 selected')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'Select Channel 59' })).not.toBeChecked();
  });

  it('removes all approvals after a confirmation', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/approvals/remove', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.approvals.removed');
      }),
    );
    serve(view({ channels: [channel()] }));
    show('approved');
    await click('Select several');
    await click('Remove all approvals');
    await agree('Remove all approvals');
    await waitFor(() => {
      expect(sent).toEqual([{ all: true }]);
    });
  });

  it('links a request to the video and its channel on YouTube', async () => {
    serve(view());
    renderPage(<YouTubePage />);
    const video = await screen.findByRole('link', { name: 'Robots' });
    expect(video).toHaveAttribute('href', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');
    expect(video).toHaveAttribute('target', '_blank');
    expect(video).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByRole('link', { name: 'Other' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/channel/UC1',
    );
  });

  it('declines a request with a note', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/requests/:id/decision', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.request.declined');
      }),
    );
    serve(view());
    renderPage(<YouTubePage />);
    await click('More about Robots');
    await userEvent.type(screen.getByLabelText('Note for the child (optional)'), 'Not yet');
    await userEvent.click(screen.getByRole('button', { name: 'Decline' }));
    await waitFor(() => {
      expect(sent).toEqual([{ action: 'decline', note: 'Not yet' }]);
    });
  });

  it('unticks the YouTube blocked service so the Watch page plays, after the admin agrees', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/categories', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: {
            code: 'youtube.categories.saved',
            text: 'Saved.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    serve(
      view({
        people: [{ ...ALEX, enabled: true }],
        categories: [{ id: 21, name: 'YouTube', blocks: true }],
      }),
    );
    show('setup');
    expect(await screen.findByText('1 blocks it.')).toBeInTheDocument();
    await click('Change: Categories that block the Watch page');
    const group = await screen.findByRole('group', {
      name: 'Categories that block YouTube on the Watch page',
    });
    expect(screen.getByText(/on, of: Alex/)).toBeInTheDocument();
    await userEvent.click(within(group).getByRole('checkbox', { name: 'YouTube' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save categories' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/YouTube Kids included/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ unticked: [21] }]);
    });
  });

  it('shows the use of the key, and that plays are free', async () => {
    serve(view());
    show('setup');
    expect(await screen.findByText('300 of 10,000.')).toBeInTheDocument();
    await click('See more');
    expect(await screen.findByText(/300 of 10,000 requests/)).toBeInTheDocument();
    expect(screen.getByText(/3 of 100 searches used today/)).toBeInTheDocument();
    expect(screen.getByText(/never uses the key/)).toBeInTheDocument();
  });

  it('says how the key and the updates stand, and looks for new videos now', async () => {
    let looked = 0;
    server.use(
      http.post('/api/v1/integrations/youtube/sync', () => {
        looked += 1;
        return ok('youtube.sync.requested');
      }),
    );
    serve(view({ sync: { last_sync_at: '2026-10-02T20:00:00Z', last_error: 'Quota used up.' } }));
    show('setup');
    // Not "working" while the last update failed.
    expect(await screen.findByText('Saved. The last update failed.')).toBeInTheDocument();
    expect(screen.getByText(/Looks for new videos every 3 hours. Last at/)).toBeInTheDocument();
    await click('Change: Limits and updates');
    expect(screen.getByText('Quota used up.')).toBeInTheDocument();
    expect(screen.getByText('From 100 to 1,000,000')).toBeInTheDocument();
    await click('Look now');
    await waitFor(() => {
      expect(looked).toBe(1);
    });
  });

  // Another key's update, before the key in use was last used.
  const OLD_UPDATE = { last_sync_at: '2026-10-02T18:00:00Z', last_error: null };
  const OLD_FAILURE = { ...OLD_UPDATE, last_error: 'Key refused.' };
  const AT = '2026-10-02T19:00:00Z';

  it.each([
    ['an update went through', { worked: true, at: AT }, OLD_UPDATE, 'Saved, and working'],
    ['an earlier key failed', { worked: true, at: AT }, OLD_FAILURE, 'Saved, and working'],
    ['it was never used', null, OLD_UPDATE, 'Saved'],
    ['it was never used and an earlier key failed', null, OLD_FAILURE, 'Saved'],
    ['its check failed', { worked: false, at: AT }, OLD_UPDATE, 'Saved. The last check failed.'],
  ])('says how the key in use did when %s', async (_, key_check, sync, words) => {
    serve(view({ key_check, sync }));
    show('setup');
    expect(await screen.findByText(words)).toBeInTheDocument();
  });
});
