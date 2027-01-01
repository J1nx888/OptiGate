import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';
import type { Me, SectionAvailability } from '@/watch/api';

import { START_MS } from './TwitchPlayerDialog';
import { resetTwitchScriptForTests, type TwitchNamespace } from './twitchPlayer';
import { TwitchSection } from './TwitchSection';
import { WATCH } from './watch';
import type {
  TwitchKidRequest,
  TwitchSearchResult,
  TwitchSearchState,
  TwitchWatchBroadcast,
  TwitchWatchChannel,
} from './watchApi';

const API = '/watch/api/v1/twitch';

// Stands in for Twitch.Player.
const player: {
  channel: string;
  video: string;
  listeners: Record<string, () => void>;
  made: number;
  destroyed: number;
  element: HTMLElement | null;
} = {
  channel: '',
  video: '',
  listeners: {},
  made: 0,
  destroyed: 0,
  element: null,
};

class FakePlayer {
  constructor(el: HTMLElement, options: { channel?: string; video?: string }) {
    player.element = el;
    player.channel = options.channel ?? '';
    player.video = options.video ? `v${options.video}` : '';
    player.listeners = {};
    player.made += 1;
  }
  getChannel() {
    return player.channel;
  }
  getVideo() {
    return player.video;
  }
  getCurrentTime() {
    return 5;
  }
  addEventListener(event: string, callback: () => void) {
    player.listeners[event] = callback;
  }
  destroy() {
    player.listeners = {};
    player.destroyed += 1;
  }
}

function channel(over: Partial<TwitchWatchChannel> = {}): TwitchWatchChannel {
  return {
    channel_id: '101',
    login: 'kidstreamer',
    display_name: 'KidStreamer',
    picture_url: null,
    live: true,
    title: 'Building a castle',
    category_name: 'Minecraft',
    no_category: false,
    playable: true,
    reason: null,
    labels: [],
    category: null,
    can_ask: false,
    asked: null,
    ...over,
  };
}

const REFUSED = channel({
  channel_id: '202',
  login: 'speedrunner',
  display_name: 'Speedrunner',
  title: 'Any% attempts',
  category_name: 'Horror Game',
  playable: false,
  reason: 'tw_label_refused',
  labels: ['Violent and Graphic Depictions'],
  can_ask: true,
});

const OFFLINE = channel({
  channel_id: '303',
  login: 'sleepy',
  display_name: 'Sleepy',
  live: false,
  title: null,
  category_name: null,
  playable: false,
  reason: 'tw_not_live',
});

const SEARCH_OFF: TwitchSearchState = {
  enabled: false,
  cap: 10,
  bonus_today: 0,
  used_today: 0,
  remaining_today: 10,
  reason: 'disabled',
  today: [],
};
const SEARCH_ON: TwitchSearchState = { ...SEARCH_OFF, enabled: true, reason: null };

function result(over: Partial<TwitchSearchResult> = {}): TwitchSearchResult {
  return {
    channel_id: '404',
    login: 'castlebuilder',
    display_name: 'CastleBuilder',
    picture_url: null,
    no_category: false,
    approved: false,
    asked: null,
    about: null,
    banner_url: null,
    ...over,
  };
}

const AVAILABLE: SectionAvailability = { available: true, reason: null, blocked_by: null };
const ME = { integrations: { twitch: AVAILABLE } } as unknown as Me;

interface Sent {
  path: string;
  body: Record<string, unknown>;
}

/** The API answering with `channels`; `poll` answers each channel poll.
 *  Returns what the page sent. */
function serve(
  channels: TwitchWatchChannel[],
  {
    poll = (id: string) => channels.find((c) => c.channel_id === id),
    requests = [] as TwitchKidRequest[],
    search = SEARCH_OFF,
    found = () => HttpResponse.json({ results: [], search }),
  }: {
    poll?: (id: string) => TwitchWatchChannel | undefined | 'gone';
    requests?: TwitchKidRequest[];
    search?: TwitchSearchState;
    found?: () => Response;
  } = {},
): Sent[] {
  const sent: Sent[] = [];
  const record = async ({ request }: { request: Request }) => {
    sent.push({
      path: new URL(request.url).pathname,
      body: (await request.json()) as Record<string, unknown>,
    });
  };
  server.use(
    http.get(`${API}/channels`, () => HttpResponse.json({ channels, poll_seconds: 60 })),
    http.get(`${API}/channels/:id`, ({ params }) => {
      const found = poll(String(params.id));
      if (!found || found === 'gone') {
        return HttpResponse.json(
          {
            error: { code: 'twitch.watch.not_approved', text: "That channel isn't on your list." },
          },
          { status: 404 },
        );
      }
      return HttpResponse.json(found);
    }),
    http.get(`${API}/requests`, () => HttpResponse.json({ items: requests })),
    http.get(`${API}/search`, () => HttpResponse.json({ search })),
    http.post(`${API}/search`, async (info) => {
      await record(info);
      return found();
    }),
    http.post(`${API}/requests`, async (info) => {
      await record(info);
      return HttpResponse.json(
        { notice: { code: 'watch.request.sent', text: 'Asked a parent.' } },
        { status: 201 },
      );
    }),
    http.post(`${API}/requests/:id/cancel`, async (info) => {
      await record(info);
      return HttpResponse.json({ notice: { code: 'x', text: 'Cancelled.' } });
    }),
    http.post(`${API}/events`, async (info) => {
      await record(info);
      return HttpResponse.json({ ok: true });
    }),
  );
  return sent;
}

function row(name: string) {
  const heading = screen.getByRole('heading', { name });
  const li = heading.closest('li');
  if (!(li instanceof HTMLElement)) throw new Error('no row');
  return within(li);
}

beforeEach(() => {
  player.channel = '';
  player.video = '';
  player.listeners = {};
  player.made = 0;
  player.destroyed = 0;
  window.Twitch = { Player: FakePlayer as unknown as TwitchNamespace['Player'] };
});

afterEach(() => {
  resetTwitchScriptForTests();
  delete window.Twitch;
});

describe("Twitch's Watch section", () => {
  it('is registered for the Watch page under its own key', () => {
    expect(WATCH.key).toBe('twitch');
  });

  it('says why it does not play here', () => {
    renderWatch(
      <TwitchSection
        me={ME}
        availability={{
          available: false,
          reason: 'blocked_now',
          blocked_by: { kind: 'schedule', name: 'Bedtime' },
        }}
      />,
    );
    expect(
      screen.getByText(
        "Twitch isn't available right now because it is blocked by the Bedtime schedule. Try again later, or ask a parent.",
      ),
    ).toBeInTheDocument();
  });

  it('lists the channels: what plays, why the others do not, offline ones as offline', async () => {
    serve([channel(), REFUSED, OFFLINE]);
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await screen.findByRole('heading', { name: 'KidStreamer' });

    expect(row('KidStreamer').getByText('Building a castle · Minecraft')).toBeInTheDocument();
    expect(row('KidStreamer').getByRole('button', { name: 'Watch KidStreamer' })).toBeEnabled();

    expect(
      row('Speedrunner').getByText(
        "This stream has labels you can't watch: Violent and Graphic Depictions.",
      ),
    ).toBeInTheDocument();
    expect(row('Speedrunner').queryByRole('button', { name: /^Watch/ })).toBeNull();

    expect(row('Sleepy').getByText('Offline')).toBeInTheDocument();
    // An offline channel's past broadcasts can still be opened.
    expect(
      row('Sleepy')
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Past broadcasts']);
  });

  it('asks a parent for a refused stream with the channel only', async () => {
    const sent = serve([REFUSED]);
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Ask a parent to let you watch this stream of Speedrunner',
      }),
    );
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/requests`,
        body: { kind: 'stream', channel_id: '202' },
      });
    });
  });

  it('does not offer Ask again while a request waits', async () => {
    serve([{ ...REFUSED, asked: 'pending' }]);
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    expect(await screen.findByText('You asked. Waiting for a parent.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Ask a parent/ })).toBeNull();
  });

  it('lists the requests, and a waiting one can be cancelled', async () => {
    const sent = serve([REFUSED], {
      requests: [
        {
          id: 7,
          kind: 'stream',
          target_id: 's1',
          title: 'Any% attempts',
          channel_id: '202',
          channel_title: 'Speedrunner',
          thumbnail_url: null,
          labels: ['Violent and Graphic Depictions'],
          category_name: null,
          status: 'pending',
          parent_note: null,
          created_at: '2026-10-23T10:00:00Z',
          decided_at: null,
        },
      ],
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    expect(await screen.findByRole('heading', { name: 'My Twitch requests' })).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole('button', { name: 'Cancel the request for Any% attempts' }),
    );
    await waitFor(() => {
      expect(sent.map((s) => s.path)).toContain(`${API}/requests/7/cancel`);
    });
  });
});

describe("Twitch's player on the Watch page", () => {
  async function open() {
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Watch KidStreamer' }));
    await waitFor(() => {
      expect(player.made).toBe(1);
    });
    expect(player.channel).toBe('kidstreamer');
  }

  it("gives Twitch's player the whole video box, not a strip at the top", async () => {
    serve([channel()]);
    await open();
    // Twitch puts its frame inside this element, so it must fill the box.
    expect(player.element?.parentElement).toBe(screen.getByTestId('twitch-player'));
    expect(player.element?.style.width).toBe('100%');
    expect(player.element?.style.height).toBe('100%');
  });

  it('reports what plays against the channel id', async () => {
    const sent = serve([channel()]);
    await open();
    act(() => {
      player.listeners.ready?.();
      player.listeners.playing?.();
    });
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/events`,
        body: { channel_id: '101', event: 'play', position: 5 },
      });
    });
  });

  it('closes a player that shows another channel, and reports it', async () => {
    const sent = serve([channel()]);
    await open();
    player.channel = 'raidtarget';
    act(() => {
      player.listeners.playing?.();
    });
    expect(
      await screen.findByText('The player showed a different channel, so it was closed.'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('twitch-player')).toBeNull();
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/events`,
        body: { channel_id: '101', event: 'unapproved', position: null, shown: 'raidtarget' },
      });
    });
  });

  it('takes the player away when the decision turns to a deny, saying why', async () => {
    serve([channel()], {
      poll: () => channel({ playable: false, reason: 'tw_category_blocked', category: 'Horror' }),
    });
    await open();
    expect(
      await screen.findByText("This stream is in Horror, a category you can't watch."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('twitch-player')).toBeNull();
  });

  it('takes the player away when the channel is no longer approved', async () => {
    serve([channel()], { poll: () => 'gone' });
    await open();
    expect(
      await screen.findByText("This channel isn't on your list any more."),
    ).toBeInTheDocument();
  });

  it('never puts anything in the page address', async () => {
    serve([channel()]);
    const before = window.location.href;
    await open();
    expect(window.location.href).toBe(before);
  });
});

function broadcast(over: Partial<TwitchWatchBroadcast> = {}): TwitchWatchBroadcast {
  return {
    video_id: '2601',
    channel_id: '101',
    title: 'Castle finale',
    description: null,
    categories: [],
    created_at: '2026-11-01T18:00:00Z',
    duration_s: 3723,
    thumbnail_url: 'https://static-cdn.jtvnw.net/cf_vods/x/2601/thumb-320x180.jpg',
    approved: true,
    playable: true,
    reason: null,
    can_ask: false,
    asked: null,
    ...over,
  };
}

const WAITING = broadcast({
  video_id: '2602',
  title: 'Moat digging',
  approved: false,
  playable: false,
  reason: 'tw_broadcast_not_approved',
  can_ask: true,
});

describe("Twitch's past broadcasts on the Watch page", () => {
  /** The API with one channel and its broadcasts; `poll` answers each
   *  broadcast's poll. Returns what the page sent. */
  function serveBroadcasts(
    broadcasts: TwitchWatchBroadcast[],
    poll: (id: string) => TwitchWatchBroadcast | undefined = (id) =>
      broadcasts.find((b) => b.video_id === id),
  ): Sent[] {
    const sent = serve([channel()]);
    server.use(
      http.get(`${API}/channels/:id/broadcasts`, () => HttpResponse.json({ broadcasts })),
      http.get(`${API}/broadcasts/:id`, ({ params }) => HttpResponse.json(poll(String(params.id)))),
      http.post(`${API}/broadcasts/:id/wont-play`, () => {
        sent.push({ path: 'wont-play', body: {} });
        return HttpResponse.json({ ok: true });
      }),
    );
    return sent;
  }

  async function openList() {
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Show past broadcasts of KidStreamer' }),
    );
    return within(await screen.findByRole('list', { name: 'Past broadcasts of KidStreamer' }));
  }

  async function play() {
    const list = await openList();
    await userEvent.click(list.getByRole('button', { name: 'Watch Castle finale' }));
    await waitFor(() => {
      expect(player.made).toBe(1);
    });
    expect(player.video).toBe('v2601');
  }

  it('lists them under the channel: an approved one plays, the others are marked', async () => {
    serveBroadcasts([broadcast(), WAITING]);
    const list = await openList();
    expect(list.getByRole('heading', { name: 'Castle finale' })).toBeVisible();
    expect(list.getAllByText('Nov 1, 2026 · 1:02:03')).toHaveLength(2);
    expect(list.getByText('Not approved yet.')).toBeVisible();
    expect(list.queryByRole('button', { name: 'Watch Moat digging' })).toBeNull();
    expect(list.getAllByRole('presentation')[0]).toHaveAttribute(
      'src',
      'https://static-cdn.jtvnw.net/cf_vods/x/2601/thumb-320x180.jpg',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Hide past broadcasts of KidStreamer' }),
    );
    expect(screen.queryByRole('list', { name: 'Past broadcasts of KidStreamer' })).toBeNull();
  });

  it('shows what each one played and its description, cut until More', async () => {
    serveBroadcasts([
      broadcast({ categories: ['Minecraft', 'Just Chatting'], description: 'Building the castle' }),
      WAITING,
    ]);
    const list = await openList();
    expect(list.getByText('Played: Minecraft, Just Chatting')).toBeVisible();
    expect(list.getAllByText(/^Played:/)).toHaveLength(1);
    expect(list.getByText('Building the castle')).toBeVisible();
    const more = list.getByRole('button', { name: 'More' });
    expect(more).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(more);
    expect(list.getByRole('button', { name: 'Less' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('asks a parent for one not approved yet, by its id only, then says it waits', async () => {
    let asked = false;
    const sent = serveBroadcasts([]);
    server.use(
      http.get(`${API}/channels/:id/broadcasts`, () =>
        HttpResponse.json({
          broadcasts: [asked ? { ...WAITING, asked: 'pending' } : WAITING],
        }),
      ),
      http.post(`${API}/requests`, async ({ request }) => {
        sent.push({ path: 'requests', body: (await request.json()) as Record<string, unknown> });
        asked = true;
        return HttpResponse.json(
          { notice: { code: 'watch.request.sent', text: 'Asked a parent.' } },
          { status: 201 },
        );
      }),
    );
    const list = await openList();
    await userEvent.click(
      list.getByRole('button', { name: 'Ask a parent to let you watch Moat digging' }),
    );
    expect(sent).toContainEqual({
      path: 'requests',
      body: { kind: 'broadcast', video_id: '2602' },
    });
    expect(await list.findByText('You asked. Waiting for a parent.')).toBeVisible();
    expect(list.queryByRole('button', { name: /^Ask a parent/ })).toBeNull();
  });

  it('asks for several ticked ones as one request, at most ten', async () => {
    const waiting = Array.from({ length: 11 }, (_, n) =>
      broadcast({ ...WAITING, video_id: String(2700 + n), title: `Part ${n + 1}` }),
    );
    let asked = false;
    const sent = serveBroadcasts([]);
    server.use(
      http.get(`${API}/channels/:id/broadcasts`, () =>
        HttpResponse.json({
          broadcasts: [
            broadcast(),
            ...waiting.map((b) => (asked && b.video_id < '2702' ? { ...b, asked: 'pending' } : b)),
          ],
        }),
      ),
      http.post(`${API}/requests/broadcasts`, async ({ request }) => {
        sent.push({
          path: 'requests/broadcasts',
          body: (await request.json()) as Record<string, unknown>,
        });
        asked = true;
        return HttpResponse.json(
          {
            notice: {
              code: 'twitch.watch.asked_several',
              text: 'Asked.',
              params: { count: 2 },
            },
          },
          { status: 201 },
        );
      }),
    );
    const list = await openList();
    expect(list.queryByRole('checkbox', { name: 'Choose Castle finale to ask for' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Ask a parent for/ })).toBeNull();
    for (const b of waiting.slice(0, 10)) {
      await userEvent.click(list.getByRole('checkbox', { name: `Choose ${b.title} to ask for` }));
    }
    expect(screen.getByRole('button', { name: 'Ask a parent for 10' })).toBeEnabled();
    expect(screen.getByText('Up to 10 at a time.')).toBeVisible();
    expect(list.getByRole('checkbox', { name: 'Choose Part 11 to ask for' })).toBeDisabled();
    for (const b of waiting.slice(2, 10)) {
      await userEvent.click(list.getByRole('checkbox', { name: `Choose ${b.title} to ask for` }));
    }
    await userEvent.click(screen.getByRole('button', { name: 'Ask a parent for 2' }));
    expect(sent).toContainEqual({
      path: 'requests/broadcasts',
      body: { video_ids: ['2700', '2701'] },
    });
    expect(await screen.findByText('Asked a parent for 2 past broadcasts.')).toBeVisible();
    await waitFor(() => {
      expect(list.queryByRole('checkbox', { name: 'Choose Part 1 to ask for' })).toBeNull();
    });
    expect(screen.queryByRole('button', { name: /^Ask a parent for/ })).toBeNull();
  });

  it('offers Ask again after a parent said not now', async () => {
    serveBroadcasts([{ ...WAITING, asked: 'declined' }]);
    const list = await openList();
    expect(list.getByText('A parent said not now.')).toBeVisible();
    expect(
      list.getByRole('button', { name: 'Ask a parent to let you watch Moat digging' }),
    ).toBeEnabled();
  });

  it('says why an approved one cannot play, and when there are none', async () => {
    serveBroadcasts([broadcast({ playable: false, reason: 'tw_blocked_by_parent' })]);
    const list = await openList();
    expect(list.getByText('A parent has blocked this channel.')).toBeVisible();
    expect(list.queryByRole('button', { name: /^Watch/ })).toBeNull();
  });

  it('reports what plays against the broadcast, and closes the player when it ends', async () => {
    const sent = serveBroadcasts([broadcast()]);
    await play();
    act(() => {
      player.listeners.playing?.();
    });
    act(() => {
      player.listeners.ended?.();
    });
    expect(await screen.findByText('The broadcast has ended.')).toBeVisible();
    expect(screen.queryByTestId('twitch-player')).toBeNull();
    expect(player.destroyed).toBe(1);
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/events`,
        body: { channel_id: '101', video_id: '2601', event: 'end', position: 5 },
      });
    });
    expect(sent).toContainEqual({
      path: `${API}/events`,
      body: { channel_id: '101', video_id: '2601', event: 'play', position: 5 },
    });
  });

  it('closes a player that went on to another video, and reports it', async () => {
    const sent = serveBroadcasts([broadcast()]);
    await play();
    act(() => {
      player.listeners.playing?.();
    });
    player.video = 'v2999';
    act(() => {
      player.listeners.playing?.();
    });
    expect(
      await screen.findByText('The player went on to a different video, so it was closed.'),
    ).toBeVisible();
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/events`,
        body: {
          channel_id: '101',
          video_id: '2601',
          event: 'unapproved',
          position: null,
          shown: '2999',
        },
      });
    });
  });

  it('says the broadcast is no longer on the list when its poll finds nothing', async () => {
    serveBroadcasts([broadcast()]);
    server.use(
      http.get(`${API}/broadcasts/:id`, () =>
        HttpResponse.json({ error: { code: 'twitch.watch.broadcast_unknown' } }, { status: 404 }),
      ),
    );
    await play();
    expect(await screen.findByText("This broadcast isn't on your list any more.")).toBeVisible();
    expect(screen.queryByTestId('twitch-player')).toBeNull();
  });

  it('takes the player away when the approval is removed, saying why', async () => {
    serveBroadcasts([broadcast()], () => WAITING);
    await play();
    expect(await screen.findByText("A parent hasn't approved this broadcast.")).toBeVisible();
    expect(screen.queryByTestId('twitch-player')).toBeNull();
  });

  describe('one that does not start', () => {
    beforeEach(() => {
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true });
    });
    afterEach(() => {
      vi.useRealTimers();
    });

    it('is given up on, reported and said to be for subscribers only, most likely', async () => {
      const sent = serveBroadcasts([broadcast()]);
      await play();
      // A subscriber-only broadcast's player fires no event at all (C13).
      act(() => {
        vi.advanceTimersByTime(START_MS);
      });
      expect(
        await screen.findByText("This broadcast can't be played. It may be for subscribers only."),
      ).toBeVisible();
      expect(screen.queryByTestId('twitch-player')).toBeNull();
      await waitFor(() => {
        expect(sent).toContainEqual({ path: 'wont-play', body: {} });
      });
    });

    it('is left alone once its player is ready, while the child takes time to tap Play', async () => {
      const sent = serveBroadcasts([broadcast()]);
      await play();
      act(() => {
        player.listeners.ready?.();
        vi.advanceTimersByTime(START_MS * 2);
      });
      expect(screen.getByTestId('twitch-player')).toBeInTheDocument();
      expect(sent).not.toContainEqual({ path: 'wont-play', body: {} });
    });

    it('is left alone once it has played', async () => {
      const sent = serveBroadcasts([broadcast()]);
      await play();
      act(() => {
        player.listeners.playing?.();
        vi.advanceTimersByTime(START_MS * 2);
      });
      expect(screen.getByTestId('twitch-player')).toBeInTheDocument();
      expect(sent).not.toContainEqual({ path: 'wont-play', body: {} });
    });
  });
});

describe("Twitch's search on the Watch page", () => {
  async function searchFor(q: string) {
    await userEvent.type(await screen.findByLabelText('Search Twitch channels'), q);
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
  }

  it('is not there until a parent switches it on', async () => {
    serve([channel()]);
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await screen.findByRole('heading', { name: 'KidStreamer' });
    expect(screen.queryByRole('search')).toBeNull();
  });

  it("shows each result's name and the no-category note, in place of the list", async () => {
    const sent = serve([channel()], {
      search: SEARCH_ON,
      found: () =>
        HttpResponse.json({
          results: [
            result(),
            result({ channel_id: '505', display_name: 'NoGame', no_category: true }),
          ],
          search: { ...SEARCH_ON, used_today: 1, remaining_today: 9 },
        }),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    expect(await screen.findByText('10 Twitch searches left today')).toBeInTheDocument();
    await searchFor('castle');

    expect(await screen.findByRole('heading', { name: 'CastleBuilder' })).toBeInTheDocument();
    expect(row('NoGame').getByText('Streaming with no category set')).toBeInTheDocument();
    expect(row('CastleBuilder').queryByText('Streaming with no category set')).toBeNull();
    expect(screen.queryByRole('heading', { name: 'KidStreamer' })).toBeNull();
    expect(screen.getByText('9 Twitch searches left today')).toBeInTheDocument();
    expect(sent).toContainEqual({ path: `${API}/search`, body: { q: 'castle' } });
    // Results never play.
    expect(screen.queryByRole('button', { name: /^Watch/ })).toBeNull();

    await userEvent.click(screen.getByRole('button', { name: 'Back to my channels' }));
    expect(await screen.findByRole('heading', { name: 'KidStreamer' })).toBeInTheDocument();
  });

  it("shows a channel's About text and banner only after More about", async () => {
    serve([], {
      search: SEARCH_ON,
      found: () =>
        HttpResponse.json({
          results: [
            result({
              about: 'I build castles. See https://example.com',
              banner_url: 'https://static-cdn.jtvnw.net/jtv_user_pictures/404-offline.png',
            }),
            result({ channel_id: '505', display_name: 'QuietOne' }),
          ],
          search: SEARCH_ON,
        }),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await searchFor('castle');
    const more = await screen.findByRole('button', { name: 'More about CastleBuilder' });
    expect(more).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/I build castles/)).toBeNull();
    await userEvent.click(more);
    expect(row('CastleBuilder').getByText(/I build castles/)).toBeInTheDocument();
    // Plain text: a web address in it isn't a link.
    expect(row('CastleBuilder').queryByRole('link')).toBeNull();
    const banner = row('CastleBuilder').getByRole('presentation');
    expect(banner).toHaveAttribute(
      'src',
      'https://static-cdn.jtvnw.net/jtv_user_pictures/404-offline.png',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show less about CastleBuilder' }));
    expect(screen.queryByText(/I build castles/)).toBeNull();

    await userEvent.click(screen.getByRole('button', { name: 'More about QuietOne' }));
    expect(
      row('QuietOne').getByText("This channel hasn't written anything about itself."),
    ).toBeInTheDocument();
    expect(row('QuietOne').queryByRole('presentation')).toBeNull();
  });

  it('asks a parent for a channel by its id only, then says it waits', async () => {
    const sent = serve([], {
      search: SEARCH_ON,
      found: () => HttpResponse.json({ results: [result()], search: SEARCH_ON }),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await searchFor('castle');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Ask a parent for the channel CastleBuilder' }),
    );
    await waitFor(() => {
      expect(sent).toContainEqual({
        path: `${API}/requests`,
        body: { kind: 'channel', channel_id: '404' },
      });
    });
    expect(
      await row('CastleBuilder').findByText('You asked. Waiting for a parent.'),
    ).toBeInTheDocument();
    expect(row('CastleBuilder').queryByRole('button', { name: /^Ask/ })).toBeNull();
  });

  it('takes a channel already approved to its row instead of asking', async () => {
    serve([channel()], {
      search: SEARCH_ON,
      found: () =>
        HttpResponse.json({
          results: [result({ channel_id: '101', display_name: 'KidStreamer', approved: true })],
          search: SEARCH_ON,
        }),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await searchFor('kid');
    expect(screen.queryByRole('button', { name: /^Ask/ })).toBeNull();
    await userEvent.click(
      await screen.findByRole('button', { name: 'KidStreamer is on your list: go to it' }),
    );
    await waitFor(() => {
      expect(document.activeElement?.id).toBe('twitch-channel-101');
    });
    expect(row('KidStreamer').getByRole('button', { name: 'Watch KidStreamer' })).toBeEnabled();
  });

  it("says when today's searches are used up, and doesn't search", async () => {
    serve([], {
      search: { ...SEARCH_ON, used_today: 10, remaining_today: 0, reason: 'daily_limit' },
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    expect(
      await screen.findByText("You've used today's Twitch searches. A parent can give you more."),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Search' })).toBeDisabled();
  });

  it("lists today's searches and runs one again even with none left", async () => {
    const sent = serve([], {
      search: {
        ...SEARCH_ON,
        used_today: 10,
        remaining_today: 0,
        reason: 'daily_limit',
        today: ['castle', 'trains'],
      },
      found: () =>
        HttpResponse.json({
          results: [result()],
          search: { ...SEARCH_ON, remaining_today: 0, reason: 'daily_limit', today: ['castle'] },
        }),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    const today = await screen.findByRole('region', { name: /You searched for these today/ });
    expect(screen.getByRole('button', { name: 'Search' })).toBeDisabled();
    // Typing one of them again is allowed, in any letter case.
    await userEvent.type(screen.getByLabelText('Search Twitch channels'), 'Trains');
    expect(screen.getByRole('button', { name: 'Search' })).toBeEnabled();
    await userEvent.clear(screen.getByLabelText('Search Twitch channels'));
    await userEvent.click(within(today).getByRole('button', { name: 'castle' }));
    expect(await screen.findByRole('heading', { name: 'CastleBuilder' })).toBeInTheDocument();
    expect(sent).toContainEqual({ path: `${API}/search`, body: { q: 'castle' } });
    expect(screen.getByLabelText('Search Twitch channels')).toHaveValue('castle');
  });

  it('shows no count with No cap', async () => {
    serve([], { search: { ...SEARCH_ON, cap: null, remaining_today: null } });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await screen.findByRole('search');
    expect(screen.queryByText(/searches? left today/)).toBeNull();
  });

  it("says why a search was refused, in the server's words", async () => {
    serve([], {
      search: SEARCH_ON,
      found: () =>
        HttpResponse.json(
          { error: { code: 'twitch.search.busy', text: 'Busy.' } },
          { status: 429 },
        ),
    });
    renderWatch(<TwitchSection me={ME} availability={AVAILABLE} />);
    await searchFor('castle');
    expect(
      await screen.findByText('Lots of searching right now. Try again in a minute.'),
    ).toBeInTheDocument();
  });
});
