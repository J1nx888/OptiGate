import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { YouTubePerson, YouTubeUsage, YouTubeView } from '@/api/endpoints/youtube';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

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

function view(over: Partial<YouTubeView> = {}): YouTubeView {
  return {
    enabled: true,
    api_key_set: true,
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
    channels: [],
    videos: [],
    unwatched: [],
    blocked: [],
    requests: [
      {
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
      },
    ],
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

describe('YouTubePage', () => {
  it('is only a setup card while the integration is off, and turns on after the admin agrees', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/enabled', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.enable.on');
      }),
    );
    serve(view({ enabled: false }));
    renderPage(<YouTubePage />);
    expect(await screen.findByText(/YouTube integration is off/)).toBeInTheDocument();
    expect(
      screen.getByText(/YouTube Kids is never changed by this integration/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'People' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on YouTube integration' }));
    const dialog = await screen.findByRole('dialog', { name: 'Turn on YouTube integration?' });
    expect(within(dialog).getByText(/Nobody is signed out of YouTube/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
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
    await userEvent.click(
      await screen.findByRole('button', { name: 'Turn on YouTube integration' }),
    );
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
    expect(await screen.findByText(/needs a free YouTube Data API key/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Turn on YouTube integration' })).toBeDisabled();
    expect(screen.getByRole('link', { name: 'How to get an API key' })).toBeInTheDocument();
  });

  it('says YouTube Kids is not changed, and turns off after a confirmation', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/enabled', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.enable.off');
      }),
    );
    serve(view());
    renderPage(<YouTubePage />);
    expect(
      await screen.findByText(/YouTube Kids is not changed by this integration/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/approvals and who was switched on are kept/),
    ).toBeInTheDocument();
    // The gap: turning it off signs nobody out.
    expect(within(dialog).getByText(/including videos you have not approved/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false }]);
    });
  });

  it('switches a person on with their options', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/:id', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.person.saved');
      }),
    );
    serve(view());
    renderPage(<YouTubePage />);
    expect(await screen.findByText('Not affected')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('YouTube integration for Alex'));
    const dialog = await screen.findByRole('dialog', {
      name: 'Switch YouTube integration on for Alex?',
    });
    expect(within(dialog).getByText(/youtube.com is blocked for Alex/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { enabled: true, include_shorts: false, search_enabled: false, search_daily_limit: 10 },
      ]);
    });
  });

  it('says so when none of the person’s devices is bump-enabled', async () => {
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
    renderPage(<YouTubePage />);
    await userEvent.click(await screen.findByLabelText('YouTube integration for Alex'));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/None of Alex's 2 devices is bump-enabled/),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toHaveLength(1);
    });
  });

  it('names the devices that will not work for a switched-on person', async () => {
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
    renderPage(<YouTubePage />);
    expect(await screen.findByText('1 of 2 devices ready')).toBeInTheDocument();
    expect(screen.getByText("1 won't work")).toBeInTheDocument();
    expect(screen.getByText(/the Watch page can't play: Laptop/)).toBeInTheDocument();
  });

  it('gives a person more searches for today', async () => {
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
    renderPage(<YouTubePage />);
    expect(await screen.findByText('10 of 12 used today')).toBeInTheDocument();
    expect(screen.getByText('includes 2 extra for today')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Give Alex more searches today' }));
    const dialog = await screen.findByRole('dialog');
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

  it('sets one channel to Shorts only', async () => {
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
    serve(
      view({
        channels: [
          {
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
            older_videos: 'loading',
            access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
          },
        ],
      }),
    );
    renderPage(<YouTubePage />);
    const choice = await screen.findByLabelText('What Blender shows');
    expect(choice).toHaveValue('videos');
    expect(screen.getByText('Loading older videos')).toBeInTheDocument();
    await userEvent.selectOptions(choice, 'Shorts only');
    await waitFor(() => {
      expect(sent).toEqual([['UC1', { content: 'shorts' }]]);
    });

    const live = screen.getByLabelText('Live streams from Blender');
    expect(live).not.toBeChecked();
    await userEvent.click(live);
    await waitFor(() => {
      expect(sent.at(-1)).toEqual(['UC1', { include_live: true }]);
    });
  });

  it('shows no "nobody is watching" card when there is nothing to decide', async () => {
    serve(view());
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('heading', { name: 'People' })).toBeInTheDocument();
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
    expect(screen.getByText('Removed by Alex, Sam')).toBeInTheDocument();
    expect(screen.getByText('Nobody has had it for 2 days')).toBeInTheDocument();
    expect(screen.getByText('Approved for nobody who is switched on')).toBeInTheDocument();
    expect(
      screen.getByText('You kept this, and still nobody has had it for 32 days'),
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

    const form = await screen.findByRole('form', { name: 'Approve or block a channel or video' });
    await userEvent.type(within(form).getByLabelText(/Channel link, @handle or ID/), '@shorts');
    await userEvent.selectOptions(within(form).getByLabelText('This channel shows'), 'Shorts only');
    await userEvent.click(within(form).getByLabelText(/Everyone/));
    await userEvent.click(within(form).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(added).toHaveLength(1);
    });
    expect(added[0]).toMatchObject({ channel: '@shorts', content: 'shorts' });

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
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('heading', { name: 'Block list (1)' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Scary clip' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    );
    // Blocking is done from the combined card, after a confirmation.
    const form = screen.getByRole('form', { name: 'Approve or block a channel or video' });
    await userEvent.type(within(form).getByLabelText(/Channel link, @handle or ID/), '@toys');
    await userEvent.click(within(form).getByRole('button', { name: 'Block' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Block @toys for everyone\?/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Block' }));
    await waitFor(() => {
      expect(sent).toEqual([{ kind: 'channel', target: '@toys' }]);
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Unblock Scary clip' }));
    await waitFor(() => {
      expect(unblocked).toEqual(['video:dQw4w9WgXcQ']);
    });
  });

  it('searches the approved channels and videos as you type', async () => {
    const access = { is_global: true, user_ids: [], group_ids: [], device_ids: [] };
    const channel = (id: string, title: string) => ({
      channel_id: id,
      title,
      handle: null,
      thumbnail_url: null,
      video_count: 3,
      last_synced_at: null,
      sync_error: null,
      include_shorts: false,
      include_videos: true,
      include_live: false,
      older_videos: 'loading' as const,
      access,
    });
    const video = (id: string, title: string, channelTitle: string) => ({
      video_id: id,
      title,
      channel_title: channelTitle,
      thumbnail_url: null,
      is_short: 0,
      embeddable: true,
      access,
    });
    serve(
      view({
        channels: [channel('UC1', 'Blender'), channel('UC2', 'Lego builds')],
        videos: [
          video('aqz-KE-bpKQ', 'Big Buck Bunny', 'Blender'),
          video('dQw4w9WgXcQ', 'Train set', 'Lego builds'),
        ],
      }),
    );
    renderPage(<YouTubePage />);
    const channels = await screen.findByRole('table', { name: 'Approved channels' });
    // Each opens on YouTube (internal #228).
    expect(await within(channels).findByRole('link', { name: 'Blender' })).toHaveAttribute(
      'href',
      'https://www.youtube.com/channel/UC1',
    );
    expect(
      within(screen.getByRole('table', { name: 'Approved videos' })).getByRole('link', {
        name: 'Big Buck Bunny',
      }),
    ).toHaveAttribute('href', 'https://www.youtube.com/watch?v=aqz-KE-bpKQ');
    await userEvent.type(screen.getByLabelText('Search approved channels'), 'lego');
    expect(within(channels).getByText('Lego builds')).toBeInTheDocument();
    expect(within(channels).queryByText('Blender')).not.toBeInTheDocument();
    const videos = screen.getByRole('table', { name: 'Approved videos' });
    // A video is found by its channel's name too.
    await userEvent.type(screen.getByLabelText('Search approved videos'), 'blender');
    expect(within(videos).getByText('Big Buck Bunny')).toBeInTheDocument();
    expect(within(videos).queryByText('Train set')).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Search approved videos'), ' zzz');
    expect(await screen.findByText('Nothing matches that search.')).toBeInTheDocument();
  });

  it('removes all approvals after a confirmation', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/youtube/approvals/remove', async ({ request }) => {
        sent.push(await request.json());
        return ok('youtube.approvals.removed');
      }),
    );
    serve(
      view({
        channels: [
          {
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
            older_videos: 'loading',
            access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
          },
        ],
      }),
    );
    renderPage(<YouTubePage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Remove all approvals' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove all approvals' }));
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
    await userEvent.type(await screen.findByLabelText('Note for the kid (optional)'), 'Not yet');
    await userEvent.click(screen.getByRole('button', { name: 'Decline' }));
    await waitFor(() => {
      expect(sent).toEqual([{ action: 'decline', note: 'Not yet' }]);
    });
  });

  it('links to the API key instructions next to the key field', async () => {
    serve(view({ api_key_set: false }));
    renderPage(<YouTubePage />);
    expect(await screen.findByRole('link', { name: 'How to get an API key' })).toHaveAttribute(
      'href',
      '/integrations/youtube/api-key',
    );
  });

  it('shows usage and that plays are free', async () => {
    serve(view());
    renderPage(<YouTubePage />);
    const card = (await screen.findByRole('heading', { name: 'API usage' })).closest(
      '.MuiCard-root',
    );
    expect(card).not.toBeNull();
    expect(await within(card as HTMLElement).findByText(/300 of 10,000 units/)).toBeInTheDocument();
    expect(
      within(card as HTMLElement).getByText(/3 of 100 searches used today/),
    ).toBeInTheDocument();
    expect(within(card as HTMLElement).getByText(/never uses quota/)).toBeInTheDocument();
  });
});
