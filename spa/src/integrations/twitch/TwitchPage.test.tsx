import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { SideNav } from '@/components/shell/SideNav';
import type { IntegrationTab } from '@/pages/integrations/layout/tabs';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage, renderWithRouter } from '@/test/renderWithProviders';

import type {
  TwitchBroadcast,
  TwitchChannel,
  TwitchPerson,
  TwitchRequest,
  TwitchView,
} from './api';
import { TwitchPage } from './TwitchPage';

const BASE = '/api/v1/integrations/twitch';

const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'OK', params: {}, level: 'success' } });

const AVA: TwitchPerson = {
  id: 1,
  display_name: 'Ava',
  enabled: true,
  labels: ['ProfanityVulgarity', 'MatureGame'],
  search_enabled: true,
  search_cap: 10,
  searches_today: 3,
  search_bonus_today: 0,
  devices: [{ id: 5, label: 'Tablet', bump_eligible: true }],
};

const BEN: TwitchPerson = {
  ...AVA,
  id: 2,
  display_name: 'Ben',
  labels: [],
  search_cap: null,
  searches_today: 4,
};

const CHANNEL: TwitchChannel = {
  channel_id: '111',
  login: 'speedy',
  display_name: 'Speedy',
  picture_url: null,
  approved_broadcasts: 14,
  access: { is_global: false, user_ids: [1], group_ids: [], device_ids: [] },
  live: {
    live: true,
    title: 'Racing all day',
    category_id: null,
    category_name: null,
    labels: [],
    no_category: true,
    checked_at: '2026-10-23T14:00:00Z',
  },
  label_exceptions: [],
  flags: { streams: 4, days: 7, labels: ['MatureGame'], categories: ['Slots'] },
  alert: true,
};

function request(over: Partial<TwitchRequest>): TwitchRequest {
  return {
    id: 1,
    kind: 'channel',
    target_id: '222',
    title: 'Cooking Corner',
    channel_id: '222',
    channel_title: 'Cooking Corner',
    thumbnail_url: null,
    labels: [],
    category_id: null,
    category_name: null,
    status: 'pending',
    parent_note: null,
    created_at: '2026-10-23T13:00:00Z',
    decided_at: null,
    login: 'cookingcorner',
    requester: { user_id: 1, device_id: null, name: 'Ava' },
    previous: null,
    stream_live: false,
    broadcast: null,
    batch_id: null,
    ...over,
  };
}

function view(over: Partial<TwitchView> = {}): TwitchView {
  return {
    enabled: true,
    credentials_set: true,
    credentials_check: { worked: true, at: '2026-10-23T14:00:00Z' },
    watch_url: 'https://optigate.home/watch',
    settings: { alert_streams: 3, alert_days: 7 },
    setting_limits: { alert_streams: { min: 0, max: 50 }, alert_days: { min: 1, max: 30 } },
    labels: [
      { id: 'DrugsIntoxication', name: 'Drugs, Intoxication, or Excessive Tobacco Use' },
      { id: 'MatureGame', name: 'Mature-rated game' },
      { id: 'ProfanityVulgarity', name: 'Significant Profanity or Vulgarity' },
    ],
    people: [AVA, BEN],
    channels: [CHANNEL],
    requests: [],
    blocked: [],
    exceptions: [],
    categories: [
      { id: 15, name: 'Social Media', blocks: true },
      { id: 23, name: 'Twitch', blocks: true },
    ],
    last_error: null,
    ...over,
  };
}

function serve(body: TwitchView) {
  server.use(http.get(BASE, () => HttpResponse.json(body)));
}

/** Records each body sent to `method path` and answers with a notice. */
function record(method: 'put' | 'post' | 'delete', path: string, code: string) {
  const sent: unknown[] = [];
  server.use(
    http[method](`${BASE}${path}`, async ({ request: req, params }) => {
      sent.push(method === 'delete' ? params : await req.json());
      return ok(code);
    }),
  );
  return sent;
}

const show = (tab: IntegrationTab) =>
  renderPage(<TwitchPage />, { path: `/integrations/twitch?tab=${tab}`, pattern: '*' });

const click = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }));

const waiting = async () => within(await screen.findByRole('list', { name: 'Waiting for you' }));

describe('settings changed elsewhere meanwhile show in an open form', () => {
  const newer = async (tab: IntegrationTab, open: string[], next: Partial<TwitchView>) => {
    serve(view());
    const { queryClient } = show(tab);
    for (const what of open) await click(`Change: ${what}`);
    serve(view(next));
    await act(() => queryClient.invalidateQueries());
  };

  it('the alert for refused streams', async () => {
    await newer('setup', ['Alert for refused streams'], {
      settings: { alert_streams: 9, alert_days: 7 },
    });
    await waitFor(() => {
      expect(screen.getByLabelText('Refused streams')).toHaveValue(9);
    });
  });

  it("a child's labels", async () => {
    await newer('children', ['Ben', 'the labels Ben may watch'], {
      people: [AVA, { ...BEN, labels: ['MatureGame'] }],
    });
    await waitFor(() => {
      expect(screen.getByRole('checkbox', { name: 'Mature-rated game' })).toBeChecked();
    });
  });

  it('the labels allowed for one child on a channel', async () => {
    const lifted = (labels: string[]) => ({
      channels: [{ ...CHANNEL, label_exceptions: [{ user_id: 2, name: 'Ben', labels }] }],
    });
    serve(view(lifted(['MatureGame'])));
    const { queryClient } = show('approved');
    await click('Change: Speedy');
    await click('Change: labels allowed for one child on Speedy');
    expect(screen.getByRole('checkbox', { name: 'Mature-rated game' })).toBeChecked();
    serve(view(lifted(['ProfanityVulgarity'])));
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => {
      expect(screen.getByRole('checkbox', { name: 'Mature-rated game' })).not.toBeChecked();
    });
  });
});

describe('TwitchPage', () => {
  it('opens on Setup while off, and needs the Client ID and secret to turn on', async () => {
    const saved = record('put', '/credentials', 'twitch.credentials.saved');
    serve(view({ enabled: false, credentials_set: false }));
    renderPage(<TwitchPage />);
    expect(await screen.findByText('Off. When on, only channels you approve play.')).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Setup', selected: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Turn on Twitch approvals' })).toBeDisabled();
    expect(screen.queryByText('Alert for refused streams')).not.toBeInTheDocument();
    await click('Change: Twitch app details');
    expect(screen.getByRole('link', { name: 'How to get a Client ID and secret' })).toHaveAttribute(
      'href',
      '/integrations/twitch/setup',
    );
    await userEvent.type(screen.getByLabelText('Client ID'), 'abcdefghijklmnopqrstuvwx');
    const secret = screen.getByLabelText('Client secret');
    expect(secret).toHaveAttribute('type', 'password');
    await userEvent.type(secret, 'zyxwvutsrqponmlkjihgfedc');
    await userEvent.click(screen.getByRole('button', { name: 'Save and check' }));
    await waitFor(() => {
      expect(saved).toEqual([
        { client_id: 'abcdefghijklmnopqrstuvwx', client_secret: 'zyxwvutsrqponmlkjihgfedc' },
      ]);
    });
    // Neither value stays on the page.
    await waitFor(() => {
      expect(screen.getByLabelText('Client secret')).toHaveValue('');
    });
    expect(screen.getByLabelText('Client ID')).toHaveValue('');
  });

  it('turns on after the admin agrees, once the pair is set', async () => {
    const sent = record('put', '/enabled', 'twitch.enable.on');
    serve(view({ enabled: false }));
    renderPage(<TwitchPage />);
    await click('Turn on Twitch approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn on Twitch integration?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('says how it is for each child, and changes the labels they may watch', async () => {
    const sent = record('put', '/people/2/labels', 'twitch.labels.saved');
    serve(view());
    show('children');
    expect(
      await screen.findByText(
        'On. 2 of 3 labels allowed. 10 searches a day, 3 used. Their device is ready.',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'On. No labels allowed. Search without a limit, 4 used today. Their device is ready.',
      ),
    ).toBeInTheDocument();
    await click('Change: Ben');
    await click('Change: the labels Ben may watch');
    await userEvent.click(screen.getByLabelText('Mature-rated game'));
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([{ labels: ['MatureGame'] }]);
    });
  });

  const BENS_LABELS = 'Change: the labels Ben may watch';
  const matureGame = () => screen.queryByLabelText('Mature-rated game');
  const closeLabels = async (button: string) => {
    await click(button);
    await waitFor(() => {
      expect(matureGame()).not.toBeInTheDocument();
    });
  };

  it('forgets labels ticked but not saved once the row is closed', async () => {
    serve(view());
    show('children');
    await click('Change: Ben');
    await click(BENS_LABELS);
    await userEvent.click(screen.getByLabelText('Mature-rated game'));
    await closeLabels(BENS_LABELS);
    await click(BENS_LABELS);
    expect(matureGame()).not.toBeChecked();
  });

  it('opens the labels as they are now, though changed elsewhere since the page loaded', async () => {
    let ben = BEN;
    server.use(
      http.get(BASE, () => HttpResponse.json(view({ people: [AVA, ben] }))),
      // Another parent allows Ben a label just before Ava's are saved here.
      http.put(`${BASE}/people/1/labels`, () => {
        ben = { ...BEN, labels: ['MatureGame'] };
        return ok('twitch.labels.saved');
      }),
    );
    show('children');
    await click('Change: Ben');
    await click('Change: Ava');
    await click('Change: the labels Ava may watch');
    await click('Save');
    expect(await screen.findByText(/On. 1 of 3 labels allowed/)).toBeInTheDocument();
    await closeLabels('Change: the labels Ava may watch');
    await click(BENS_LABELS);
    expect(matureGame()).toBeChecked();
  });

  it('sets a search cap or No cap, and gives more searches today', async () => {
    const saved = record('put', '/people/1', 'twitch.person.saved');
    const bonus = record('post', '/people/1/search-bonus', 'twitch.search_bonus.added');
    serve(view());
    show('children');
    await click('Change: Ava');
    await userEvent.click(screen.getByRole('combobox', { name: /Per day/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'No cap' }));
    await waitFor(() => {
      expect(saved).toEqual([{ enabled: true, search_enabled: true, search_cap: null }]);
    });
    // Only Ava has it: Ben has no cap, so nothing to add to.
    await click(/^More today/);
    const dialog = await screen.findByRole('dialog', { name: 'Give Ava more searches today?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Give searches' }));
    await waitFor(() => {
      expect(bonus).toEqual([{ extra: 10 }]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it('turns it off for a child after saying what that means', async () => {
    const saved = record('put', '/people/1', 'twitch.person.saved');
    serve(view());
    show('children');
    await click('Change: Ava');
    await click('Turn off for Ava');
    const dialog = await screen.findByRole('dialog', {
      name: 'Switch Twitch integration off for Ava?',
    });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(saved).toEqual([{ enabled: false, search_enabled: true, search_cap: 10 }]);
    });
  });

  it('tags both kinds of request and answers each its own way', async () => {
    const sent = record('post', '/requests/:id/decision', 'twitch.request.declined');
    serve(
      view({
        requests: [
          request({}),
          request({
            id: 2,
            kind: 'stream',
            target_id: 's-1',
            title: 'Late night run',
            channel_id: '111',
            channel_title: 'Speedy',
            login: 'speedy',
            labels: ['MatureGame'],
            category_id: '55',
            category_name: 'Slots',
            stream_live: true,
          }),
        ],
      }),
    );
    renderPage(<TwitchPage />);
    const list = await waiting();
    // Each channel opens on twitch.tv, as the approved channels do.
    expect(list.getByRole('link', { name: 'Cooking Corner' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/cookingcorner',
    );
    expect(list.getByRole('link', { name: 'Speedy' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/speedy',
    );
    expect(list.getByRole('link', { name: 'Cooking Corner' })).toHaveAttribute('target', '_blank');
    expect(list.getByText(/^Channel\. Approving it allows it for Ava only/)).toBeInTheDocument();
    expect(
      list.getByText(/^One stream\. Refused for: Mature-rated game; the blocked category Slots\./),
    ).toBeInTheDocument();
    expect(list.getByText(/Covers this stream only, for Ava/)).toBeInTheDocument();
    await click('More about Late night run');
    expect(list.getByText(/change Ava's labels in Children/)).toBeInTheDocument();
    await userEvent.click(list.getByRole('button', { name: 'Allow this stream' }));
    await userEvent.click(list.getByRole('button', { name: 'Approve channel' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { action: 'allow_stream', note: '', confirm_blocked: false },
        { action: 'approve_channel', note: '', confirm_blocked: false },
      ]);
    });
  });

  it('approves a past broadcast request after confirming its blocked category', async () => {
    const sent = record('post', '/requests/:id/decision', 'twitch.broadcasts.approved');
    serve(
      view({
        requests: [
          request({
            id: 3,
            kind: 'broadcast',
            target_id: '2601',
            title: 'Late night',
            channel_id: '111',
            channel_title: 'Speedy',
            login: 'speedy',
            category_id: '55',
            category_name: 'Slots',
            broadcast: {
              video_id: '2601',
              channel_id: '111',
              channel_title: 'Speedy',
              title: 'Late night',
              description: null,
              created_at: '2026-11-01T18:00:00Z',
              duration_s: 3600,
              thumbnail_url: null,
              url: 'https://www.twitch.tv/videos/2601',
              approved: false,
              approved_at: null,
              approved_by: null,
              wont_play: false,
              category_known: true,
              categories: [
                { id: '509658', name: 'Just Chatting', blocked: false },
                { id: '55', name: 'Slots', blocked: true },
              ],
              labels: ['MatureGame'],
            },
          }),
        ],
      }),
    );
    renderPage(<TwitchPage />);
    const list = await waiting();
    expect(list.getByText(/^Past broadcast\. Approving it lets everyone/)).toBeInTheDocument();
    expect(list.getByRole('link', { name: 'Late night' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/videos/2601',
    );
    expect(list.getByText('Showed Slots, a blocked category')).toBeInTheDocument();
    expect(list.getByText('Seen in: Just Chatting')).toBeInTheDocument();
    // Twitch's name for the label, not its id (internal #463).
    expect(list.getByText('Marked: Mature-rated game')).toBeInTheDocument();
    await userEvent.click(list.getByRole('button', { name: 'Approve broadcast' }));
    const confirm = await screen.findByRole('dialog', {
      name: 'Approve despite a blocked category?',
    });
    expect(within(confirm).getByText('Late night: Slots')).toBeInTheDocument();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Approve anyway' }));
    await waitFor(() => {
      expect(sent).toEqual([{ action: 'approve_broadcast', note: '', confirm_blocked: true }]);
    });
  });

  it('answers past broadcasts asked for together on one card', async () => {
    const sent = record('post', '/requests/batches/:id/decision', 'twitch.broadcasts.approved');
    const asked = (
      id: number,
      videoId: string,
      title: string,
      over: Partial<TwitchBroadcast> = {},
    ) =>
      request({
        id,
        kind: 'broadcast',
        target_id: videoId,
        title,
        channel_id: '111',
        channel_title: 'Speedy',
        login: 'speedy',
        batch_id: 'abcdef0123456789',
        broadcast: {
          video_id: videoId,
          channel_id: '111',
          channel_title: 'Speedy',
          title,
          description: null,
          created_at: '2026-11-01T18:00:00Z',
          duration_s: 3600,
          thumbnail_url: null,
          url: `https://www.twitch.tv/videos/${videoId}`,
          approved: false,
          approved_at: null,
          approved_by: null,
          wont_play: false,
          category_known: true,
          categories: [{ id: '509658', name: 'Just Chatting', blocked: false }],
          labels: [],
          ...over,
        },
      });
    serve(
      view({
        requests: [
          asked(4, '2604', 'Part 3'),
          asked(3, '2603', 'Part 2', {
            categories: [{ id: '55', name: 'Slots', blocked: true }],
          }),
          { ...asked(2, '2602', 'Part 1'), broadcast: null },
          request({ id: 1, title: 'Cooking Corner' }),
        ],
      }),
    );
    renderPage(<TwitchPage />);
    const list = await waiting();
    expect(list.getAllByRole('button', { name: /^More about/ })).toHaveLength(2);
    expect(list.getByText(/^3 past broadcasts\./)).toBeInTheDocument();
    expect(list.getByRole('link', { name: 'Part 3' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/videos/2604',
    );
    expect(list.getByText('Showed Slots, a blocked category')).toBeInTheDocument();
    expect(
      list.getByText("Twitch doesn't have this one any more. It can only be declined."),
    ).toBeInTheDocument();
    expect(list.getByRole('checkbox', { name: 'Approve Part 1' })).toBeDisabled();
    expect(list.getByRole('checkbox', { name: 'Approve Part 1' })).not.toBeChecked();
    await userEvent.click(list.getByRole('checkbox', { name: 'Approve Part 3' }));
    await userEvent.click(list.getByRole('button', { name: 'Approve ticked (1)' }));
    const confirm = await screen.findByRole('dialog', {
      name: 'Approve despite a blocked category?',
    });
    expect(within(confirm).getByText('Part 2: Slots')).toBeInTheDocument();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Approve anyway' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    await userEvent.click(screen.getByRole('button', { name: 'Decline all' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { video_ids: ['2603'], note: '', confirm_blocked: true },
        { video_ids: [], note: '', confirm_blocked: false },
      ]);
    });
  });

  it('a past broadcast Twitch no longer has can only be declined', async () => {
    serve(
      view({
        requests: [request({ kind: 'broadcast', target_id: '2601', title: 'Gone one' })],
      }),
    );
    renderPage(<TwitchPage />);
    const list = await waiting();
    expect(
      list.getByText("Twitch doesn't have this broadcast any more. There's nothing to approve."),
    ).toBeInTheDocument();
    expect(list.queryByRole('button', { name: 'Approve broadcast' })).toBeNull();
    expect(list.getByRole('button', { name: 'Decline' })).toBeEnabled();
  });

  it('names a channel without a link on a request made before its login was kept', async () => {
    serve(view({ requests: [request({ title: 'Old Request', login: null })] }));
    renderPage(<TwitchPage />);
    const list = await waiting();
    expect(list.getByText('Old Request')).toBeInTheDocument();
    expect(list.queryByRole('link')).toBeNull();
  });

  it('a stream that has ended can only be declined', async () => {
    serve(
      view({
        requests: [request({ kind: 'stream', target_id: 's-1', labels: ['MatureGame'] })],
      }),
    );
    renderPage(<TwitchPage />);
    const list = await waiting();
    expect(list.getByText("This stream has ended. There's nothing to allow.")).toBeInTheDocument();
    expect(list.queryByRole('button', { name: 'Allow this stream' })).toBeNull();
    expect(list.getByRole('button', { name: 'Decline' })).toBeInTheDocument();
  });

  it('says how an approved channel is, and what was refused on it', async () => {
    serve(view());
    server.use(
      http.get('/api/v1/lookups/entities', () =>
        HttpResponse.json({
          users: [{ id: 1, label: 'Ava', username: 'ava' }],
          groups: [],
          devices: [],
        }),
      ),
    );
    renderPage(<TwitchPage />);
    // Nothing waits, so it opens on the channels.
    expect(
      await screen.findByText(
        'For Ava. Live and 14 past broadcasts. On air now. Several streams were refused.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Speedy' })).toHaveAttribute(
      'href',
      'https://www.twitch.tv/speedy',
    );
    expect(screen.getByRole('link', { name: 'Past broadcasts not approved yet' })).toHaveAttribute(
      'href',
      '/integrations/twitch/broadcasts',
    );
    await click('Change: Speedy');
    expect(screen.getByText('Live: Racing all day.')).toBeInTheDocument();
    expect(
      screen.getByText(/No category set: the category block list can't apply/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'Refused in 4 streams in the last 7 days. Labels: Mature-rated game. Categories: Slots.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/Refused often enough for your alert/)).toBeInTheDocument();
  });

  it('removes a channel, and blocks one, after asking', async () => {
    const removed = record('delete', '/channels/:id', 'twitch.channel.removed');
    const blocked = record('post', '/blocked', 'twitch.blocked.channel_added');
    serve(view());
    show('approved');
    await click('Change: Speedy');
    await click('Remove Speedy');
    let dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(removed).toEqual([{ id: '111' }]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await click('Block Speedy for everyone');
    dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Block' }));
    await waitFor(() => {
      expect(blocked).toEqual([{ kind: 'channel', channel_id: '111' }]);
    });
  });

  it('adds a channel for the children chosen, and says so when nothing was pasted', async () => {
    const sent = record('post', '/channels', 'twitch.channel.approved');
    serve(view());
    show('approved');
    await click('Add a channel');
    const form = within(await screen.findByRole('form', { name: 'Add a channel' }));
    // C9: chat a streamer draws into the picture can't be removed.
    expect(form.getByText(/a streamer can draw chat into the video picture/)).toBeInTheDocument();
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    expect(form.getByText('Type or paste a channel first')).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.type(form.getByLabelText('Channel name or twitch.tv link'), 'speedy');
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          channel: 'speedy',
          access: { is_global: false, user_ids: [], group_ids: [], device_ids: [] },
        },
      ]);
    });
  });

  it('allows one child only the labels ticked, never one already allowed', async () => {
    const sent = record('put', '/channels/111/exceptions/1', 'twitch.exception.saved');
    serve(
      view({
        channels: [
          {
            ...CHANNEL,
            label_exceptions: [{ user_id: 1, name: 'Ava', labels: ['DrugsIntoxication'] }],
          },
        ],
      }),
    );
    show('approved');
    await click('Change: Speedy');
    expect(
      screen.getByText('Ava: Drugs, Intoxication, or Excessive Tobacco Use.'),
    ).toBeInTheDocument();
    await click('Change: labels allowed for one child on Speedy');
    expect(
      screen.getByLabelText('Mature-rated game is allowed for Ava everywhere already'),
    ).toBeDisabled();
    await userEvent.click(screen.getByLabelText('Drugs, Intoxication, or Excessive Tobacco Use'));
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([{ labels: [] }]);
    });
  });

  it('finds a category and blocks it after the admin agrees', async () => {
    const sent = record('post', '/blocked', 'twitch.blocked.category_added');
    server.use(
      http.get(`${BASE}/categories`, ({ request: req }) =>
        HttpResponse.json({
          categories:
            new URL(req.url).searchParams.get('q') === 'slo'
              ? [
                  { id: '55', name: 'Slots', blocked: false },
                  { id: '56', name: 'Slow TV', blocked: true },
                ]
              : [],
        }),
      ),
    );
    serve(view());
    show('approved');
    await click(/^Blocked for everyone, 0/);
    await userEvent.type(await screen.findByLabelText('Find a category to block'), 'slo');
    const found = await screen.findByRole('list', { name: 'Find a category to block' });
    expect(within(found).getByText('Slots')).toBeInTheDocument();
    // Already on the list: nothing to press.
    expect(within(found).getByText('Blocked')).toBeInTheDocument();
    expect(within(found).getAllByRole('button')).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Block the category Slots' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Block' }));
    await waitFor(() => {
      expect(sent).toEqual([{ kind: 'category', category_id: '55', name: 'Slots' }]);
    });
  });

  it("says why when Twitch's categories can't be searched", async () => {
    server.use(
      http.get(`${BASE}/categories`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'twitch.unreachable',
              text: "Couldn't reach Twitch. Try again in a minute.",
              params: {},
            },
          },
          { status: 502 },
        ),
      ),
    );
    serve(view());
    show('approved');
    await click(/^Blocked for everyone, 0/);
    await userEvent.type(await screen.findByLabelText('Find a category to block'), 'slo');

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Couldn't reach Twitch. Try again in a minute.",
    );
  });

  it('withdraws a one-stream exception', async () => {
    const sent = record('delete', '/exceptions/:id', 'twitch.exception.withdrawn');
    serve(
      view({
        exceptions: [
          {
            id: 7,
            channel_id: '111',
            channel_title: 'Speedy',
            stream_id: 's-1',
            stream_title: 'Late night run',
            labels: ['MatureGame'],
            category_id: null,
            category_name: null,
            who: 'Ava',
            created_at: '2026-10-23T13:30:00Z',
          },
        ],
      }),
    );
    show('waiting');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Withdraw the exception on Speedy' }),
    );
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/stops playing for Ava/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Withdraw' }));
    await waitFor(() => {
      expect(sent).toEqual([{ id: '7' }]);
    });
  });

  it('unticks a category that blocks Twitch after the admin agrees', async () => {
    const sent = record('put', '/categories', 'twitch.categories.saved');
    serve(view());
    show('setup');
    await click('Change: Categories that block the Watch page');
    const group = await screen.findByRole('group', {
      name: 'Categories that block Twitch on the Watch page',
    });
    expect(screen.getByText(/on, of: Ava, Ben/)).toBeInTheDocument();
    const save = screen.getByRole('button', { name: 'Save categories' });
    // All ticked: nothing to save until one changes.
    expect(save).toBeDisabled();
    expect(within(group).getByRole('checkbox', { name: 'Twitch' })).toBeChecked();
    await userEvent.click(within(group).getByRole('checkbox', { name: 'Social Media' }));
    await userEvent.click(save);
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(/Social Media no longer block approved Twitch channels/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/hasn't been checked yet/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ unticked: [15] }]);
    });
  });

  it('ticks a category again without asking', async () => {
    const sent = record('put', '/categories', 'twitch.categories.saved');
    serve(
      view({
        people: [{ ...AVA, enabled: false }],
        categories: [{ id: 15, name: 'Social Media', blocks: false }],
      }),
    );
    show('setup');
    await click('Change: Categories that block the Watch page');
    const group = await screen.findByRole('group', {
      name: 'Categories that block Twitch on the Watch page',
    });
    expect(screen.getByText(/Nobody is switched on yet/)).toBeInTheDocument();
    const box = within(group).getByRole('checkbox', { name: 'Social Media' });
    expect(box).not.toBeChecked();
    await userEvent.click(box);
    await userEvent.click(screen.getByRole('button', { name: 'Save categories' }));
    await waitFor(() => {
      expect(sent).toEqual([{ unticked: [] }]);
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('says so when no category carries Twitch', async () => {
    serve(view({ categories: [] }));
    show('setup');
    expect(
      await screen.findByText(/None of your categories has Twitch's sites in it/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save categories' })).not.toBeInTheDocument();
  });

  it.each([
    ['worked', { worked: true, at: '2026-10-23T14:45:00Z' }, 'Saved, and working'],
    ['failed', { worked: false, at: '2026-10-23T14:30:00Z' }, 'Saved. The last check failed.'],
    ['was never made', null, 'Saved'],
  ])(
    'says how the details in use did when their last check %s, with no channel approved',
    async (_, credentials_check, words) => {
      const last_error = {
        ts: '2026-10-23T14:30:00Z',
        method: 'oauth2/token',
        purpose: 'setup',
        outcome: 'bad_credentials',
      };
      serve(view({ credentials_check, last_error, channels: [] }));
      show('setup');
      expect(await screen.findByText(words)).toBeInTheDocument();
    },
  );

  it('saves the alert settings', async () => {
    const sent = record('put', '/settings', 'twitch.settings.saved');
    serve(view());
    show('setup');
    expect(await screen.findByText('After 3 streams in 7 days')).toBeInTheDocument();
    await click('Change: Alert for refused streams');
    const form = await screen.findByRole('form', { name: 'Alert for refused streams' });
    const streams = within(form).getByLabelText('Refused streams');
    await userEvent.clear(streams);
    await userEvent.type(streams, '0');
    await userEvent.click(within(form).getByRole('button', { name: 'Save alert' }));
    await waitFor(() => {
      expect(sent).toEqual([{ alert_streams: 0, alert_days: 7 }]);
    });
  });
});

describe("Twitch's sidebar entry", () => {
  it('is marked, with Integrations, while a request is waiting', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, integration_requests: { twitch: 2 } }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const group = within(nav).getByRole('button', { name: /Integrations/ });
    expect(await within(group).findByText('2 Twitch requests waiting')).toBeInTheDocument();
    expect(within(group).getByText('!')).toBeInTheDocument();
    await userEvent.click(group);
    expect(
      within(within(nav).getByRole('link', { name: /Twitch/ })).getByText('!'),
    ).toBeInTheDocument();
    expect(within(within(nav).getByRole('link', { name: /YouTube/ })).queryByText('!')).toBeNull();
  });
});
