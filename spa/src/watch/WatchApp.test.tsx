import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { Catalog, KidRequest, Me, SearchResponse, Video } from './api';
import type * as PlayerModule from './player';
import { WatchApp } from './WatchApp';

// The player itself is covered by PlayerDialog.test.tsx; here it never loads.
vi.mock('./player', async (importOriginal) => {
  const actual = await importOriginal<typeof PlayerModule>();
  return { ...actual, loadYouTubeApi: vi.fn(() => new Promise(() => undefined)) };
});

const search = {
  enabled: true,
  daily_limit: 10,
  remaining_today: 10,
  live_available: true,
  reason: null,
  retention_days: 5,
} as const;

function me(over: Partial<Me> = {}): Me {
  return {
    watch_url: 'https://optigate.home/watch',
    origin_ok: true,
    known: true,
    name: 'Alex',
    stage: 'curated',
    bump_ok: true,
    include_shorts: false,
    search: { ...search },
    ...over,
  };
}

const video = (id: string, title: string, short = 0): Video => ({
  video_id: id,
  title,
  channel_id: 'UC1',
  channel_title: 'Blender',
  thumbnail_url: null,
  published_at: null,
  duration_seconds: 125,
  is_short: short,
});

const CATALOG: Catalog = {
  channels: [{ channel_id: 'UC1', title: 'Blender', thumbnail_url: null }],
  recent: [video('aqz-KE-bpKQ', 'Big Buck Bunny')],
  shorts: [],
  approved_videos: [],
  removed: { channels: [], videos: [] },
};
const NO_REMOVED = { channels: [], videos: [] };

/** The page section a heading names. */
function section(heading: HTMLElement) {
  const root = heading.closest('section');
  if (!(root instanceof HTMLElement)) throw new Error('no section');
  return within(root);
}

function serve(
  m: Me,
  {
    catalog = CATALOG,
    requests = [] as KidRequest[],
    extra = [] as Parameters<typeof server.use>,
  } = {},
) {
  server.use(
    http.get('/watch/api/v1/me', () => HttpResponse.json(m)),
    http.get('/watch/api/v1/catalog', () => HttpResponse.json(catalog)),
    // The long home lists load a page at a time; here they are one page.
    http.get('/watch/api/v1/catalog/videos/:list', ({ params }) =>
      HttpResponse.json({
        videos: params.list === 'shorts' ? catalog.shorts : catalog.recent,
        next_page: null,
      }),
    ),
    http.get('/watch/api/v1/requests', () => HttpResponse.json({ items: requests })),
    http.get('/watch/api/v1/videos/:id/description', () =>
      HttpResponse.json({ description: 'Plans at https://example.com/plans.' }),
    ),
    ...extra,
  );
}

describe('WatchApp', () => {
  it.each([
    [{ stage: 'kids' }, /isn't turned on for you/],
    [{ known: false, name: undefined }, /doesn't know this device yet/],
    [{ bump_ok: false }, /filtering certificate/],
    [{ blocked_now: true }, /isn't available right now/],
    [
      { blocked_now: true, blocked_by: { kind: 'schedule', name: 'School' } },
      /because it is blocked by the School schedule/,
    ],
    [
      { blocked_now: true, blocked_by: { kind: 'category', name: 'Entertainment' } },
      /because the Entertainment category is blocked for you/,
    ],
    [
      { blocked_now: true, blocked_by: { kind: 'domain', name: '' } },
      /blocked by a rule a parent set/,
    ],
  ] as const)('explains why nothing plays (%#)', async (over, text) => {
    serve(me(over));
    renderWatch(<WatchApp />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByText('Big Buck Bunny')).not.toBeInTheDocument();
  });

  it('says when OptiGate cannot be reached', async () => {
    server.use(http.get('/watch/api/v1/me', () => HttpResponse.json({}, { status: 500 })));
    renderWatch(<WatchApp />);
    expect(await screen.findByText(/can't be reached right now/)).toBeInTheDocument();
  });

  it('links back to the Kids Dashboard, which the installed app has no other way to reach', async () => {
    serve(me());
    renderWatch(<WatchApp />);
    expect(await screen.findByRole('link', { name: 'Back to the Kids Dashboard' })).toHaveAttribute(
      'href',
      '/kids',
    );
  });

  it('links to the canonical address when opened elsewhere', async () => {
    serve(me({ origin_ok: false }));
    renderWatch(<WatchApp />);
    expect(await screen.findByRole('link', { name: 'Open the Watch page' })).toHaveAttribute(
      'href',
      'https://optigate.home/watch',
    );
  });

  it('shows the approved catalogue and opens the player for a video', async () => {
    serve(me());
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: /^Big Buck Bunny/ }));
    expect(await screen.findByRole('dialog', { name: 'Big Buck Bunny' })).toBeInTheDocument();
  });

  it('puts Shorts and directly approved videos on their own tabs, or shows a hint when empty', async () => {
    serve(me({ include_shorts: true }), {
      catalog: {
        ...CATALOG,
        shorts: [video('shortAAAAAA', 'A Short', 1)],
        approved_videos: [video('dQw4w9WgXcQ', 'One-off')],
      },
    });
    const { unmount } = renderWatch(<WatchApp />);
    expect(await screen.findByRole('tab', { name: 'All videos (1)' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(screen.getByText('Big Buck Bunny')).toBeInTheDocument();
    expect(screen.queryByText('A Short')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Shorts (1)' }));
    expect(screen.getByText('A Short')).toBeInTheDocument();
    expect(screen.queryByText('Big Buck Bunny')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Videos approved for you (1)' }));
    expect(screen.getByText('One-off')).toBeInTheDocument();
    expect(screen.queryByText('A Short')).not.toBeInTheDocument();
    unmount();
    serve(me(), {
      catalog: { channels: [], recent: [], shorts: [], approved_videos: [], removed: NO_REMOVED },
    });
    renderWatch(<WatchApp />);
    expect(await screen.findByText(/Nothing to watch yet/)).toBeInTheDocument();
  });

  it('opens My requests as its own page, cancels a waiting one and dismisses an answered one', async () => {
    const calls: string[] = [];
    const notice = (code: string) =>
      HttpResponse.json({ notice: { code, text: 'Done', params: {}, level: 'success' } });
    const request = (id: number, title: string, status: KidRequest['status']): KidRequest => ({
      id,
      kind: 'video',
      target_id: 'dQw4w9WgXcQ',
      title,
      channel_title: 'Other',
      thumbnail_url: null,
      status,
      parent_note: status === 'declined' ? 'Not yet' : null,
      created_at: '2026-10-03T10:00:00Z',
      decided_at: null,
    });
    serve(me(), {
      requests: [
        request(1, 'Robots', 'pending'),
        request(2, 'Trains', 'declined'),
        request(3, 'Planes', 'approved'),
      ],
      extra: [
        http.post('/watch/api/v1/requests/:id/:action', ({ params }) => {
          calls.push(`${String(params.action)}:${String(params.id)}`);
          return notice('watch.request.cancelled');
        }),
        http.post('/watch/api/v1/requests/dismiss-answered', () => {
          calls.push('dismiss-answered');
          return notice('watch.request.dismissed_all');
        }),
      ],
    });
    renderWatch(<WatchApp />);
    expect(await screen.findByText('Big Buck Bunny')).toBeInTheDocument();
    expect(screen.queryByText('Robots')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'My requests (1 waiting)' }));
    expect(await screen.findByRole('heading', { name: 'My requests' })).toBeInTheDocument();
    expect(screen.queryByText('Big Buck Bunny')).not.toBeInTheDocument();
    expect(screen.getByText('Not now')).toBeInTheDocument();
    expect(screen.getByText('Note from a parent: Not yet')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel the request for Robots' }));
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss Trains' }));
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss all answered' }));
    await waitFor(() => {
      expect(calls).toEqual(['cancel:1', 'dismiss:2', 'dismiss-answered']);
    });
    await userEvent.click(screen.getByRole('button', { name: 'Back to my videos' }));
    expect(await screen.findByText('Big Buck Bunny')).toBeInTheDocument();
  });

  it('lists the searches made today under the YouTube search box and opens one again', async () => {
    const asked: unknown[] = [];
    serve(me({ search: { ...search, today: ['phil wickham', 'robots'] } }), {
      extra: [
        http.post('/watch/api/v1/youtube-search', async ({ request }) => {
          asked.push(await request.json());
          const response: SearchResponse = {
            source: 'cache',
            results: [],
            search: { ...search, today: ['phil wickham', 'robots'] },
          };
          return HttpResponse.json(response);
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await screen.findByRole('button', { name: /My requests/ });
    expect(screen.queryByText(/You searched for these today/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Search YouTube' }));
    expect(screen.getByText(/You searched for these today/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'phil wickham' }));
    await waitFor(() => {
      expect(asked).toEqual([{ q: 'phil wickham' }]);
    });
    expect(screen.getByLabelText('Search')).toHaveValue('phil wickham');
  });

  it('keeps My requests and Manage together, and hides Manage on a search', async () => {
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/catalog/search', () =>
          HttpResponse.json({ videos: [], next_page: null }),
        ),
      ],
    });
    renderWatch(<WatchApp />);
    const manage = await screen.findByRole('button', { name: 'Manage' });
    const requests = screen.getByRole('button', { name: 'My requests' });
    expect(manage.parentElement).toBe(requests.parentElement);
    await userEvent.type(screen.getByLabelText('Search'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(screen.queryByRole('button', { name: 'Manage' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'My requests' })).toBeInTheDocument();
  });

  it('hides a single video inside a channel from Manage', async () => {
    const sent: unknown[] = [];
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', () =>
          HttpResponse.json({
            channel: { ...CATALOG.channels[0], synced: true },
            videos: [video('aqz-KE-bpKQ', 'Boring one')],
            next_page: null,
          }),
        ),
        http.post('/watch/api/v1/removed', async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json({
            notice: { code: 'watch.removed.done', text: 'Removed', params: {}, level: 'success' },
          });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Blender' }));
    expect(await screen.findByText('Boring one')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Hide Boring one' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Manage' }));
    expect(screen.getByText(/Hide a video you don't want to see/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Hide Boring one' }));
    await waitFor(() => {
      expect(sent).toEqual([{ kind: 'video', target_id: 'aqz-KE-bpKQ' }]);
    });
  });

  it('lets a kid take a channel and an approved video off their page', async () => {
    const sent: unknown[] = [];
    serve(me(), {
      catalog: { ...CATALOG, approved_videos: [video('dQw4w9WgXcQ', 'One-off')] },
      extra: [
        http.post('/watch/api/v1/removed', async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json({
            notice: { code: 'watch.removed.done', text: 'Removed from your Watch page.' },
          });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Manage' }));
    expect(screen.getByText(/It only changes your page/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'All videos' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Remove Blender'));
    await userEvent.click(await screen.findByLabelText('Remove One-off'));
    await waitFor(() => {
      expect(sent).toEqual([
        { kind: 'channel', target_id: 'UC1' },
        { kind: 'video', target_id: 'dQw4w9WgXcQ' },
      ]);
    });
    expect(await screen.findByText(/Removed from your Watch page/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByRole('tab', { name: /All videos/ })).toBeInTheDocument();
  });

  it('lists what was removed and puts it back, even when nothing else is left', async () => {
    const sent: unknown[] = [];
    serve(me(), {
      catalog: {
        channels: [],
        recent: [],
        shorts: [],
        approved_videos: [],
        removed: {
          channels: [{ channel_id: 'UC9', title: 'Toy unboxing', thumbnail_url: null }],
          videos: [],
        },
      },
      extra: [
        http.post('/watch/api/v1/removed/restore', async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json({ notice: { code: 'watch.removed.restored', text: 'Back.' } });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    expect(await screen.findByText(/You removed everything from your page/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Manage' }));
    expect(screen.getByText(/Only you can see this list/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Put back Toy unboxing' }));
    await waitFor(() => {
      expect(sent).toEqual([{ kind: 'channel', target_id: 'UC9' }]);
    });
  });

  it('opens a channel and loads its next page as the end of the list comes near', async () => {
    const pages: string[] = [];
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', ({ request }) => {
          const page = new URL(request.url).searchParams.get('page') ?? '0';
          pages.push(page);
          return HttpResponse.json({
            channel: CATALOG.channels[0],
            videos: [
              video(
                page === '0' ? 'aqz-KE-bpKQ' : 'YE7VzlLtp-4',
                page === '0' ? 'Page one' : 'Page two',
              ),
            ],
            next_page: page === '0' ? 1 : null,
          });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Blender' }));
    expect(await screen.findByText('Page one')).toBeInTheDocument();
    expect(await screen.findByText('Page two')).toBeInTheDocument();
    expect(pages).toEqual(['0', '1']);
    await userEvent.click(screen.getByRole('button', { name: 'All channels' }));
    expect(await screen.findByText('Big Buck Bunny')).toBeInTheDocument();
  });

  it('shows streams on air on the home page, and upcoming ones with their start on the channel', async () => {
    const onAir: Video = { ...video('liveAAAAAAA', 'Building live'), live_state: 'live' };
    const soon: Video = {
      ...video('soonAAAAAAA', 'Next week'),
      live_state: 'upcoming',
      live_starts_at: '2026-10-20T18:00:00Z',
    };
    serve(me(), {
      catalog: { ...CATALOG, live: [onAir] },
      extra: [
        http.get('/watch/api/v1/channels/:id', () =>
          HttpResponse.json({
            channel: CATALOG.channels[0],
            live: [onAir, soon],
            videos: [video('aqz-KE-bpKQ', 'Big Buck Bunny')],
            next_page: null,
          }),
        ),
      ],
    });
    renderWatch(<WatchApp />);

    const row = section(await screen.findByRole('heading', { name: 'Live now' }));
    expect(row.getByText('LIVE')).toBeInTheDocument();
    expect(row.queryByText(/2:05/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^Blender$/ }));
    const coming = section(await screen.findByRole('heading', { name: 'Live and coming up' }));
    expect(coming.getByText('Upcoming')).toBeInTheDocument();
    expect(coming.getByText(/^Starts /)).toBeInTheDocument();
    // Nothing to play before it starts: the tile isn't a button, and has no star.
    expect(coming.queryByRole('button', { name: /Next week/ })).not.toBeInTheDocument();
    expect(coming.getByRole('button', { name: /^LIVE Building live/ })).toBeInTheDocument();
  });

  it('shows placeholders while the page loads, and says when a channel is still being fetched', async () => {
    serve(me(), {
      catalog: { ...CATALOG, recent: [], syncing: true },
      extra: [
        http.get('/watch/api/v1/channels/:id', () =>
          HttpResponse.json({
            channel: { ...CATALOG.channels[0], synced: false },
            videos: [],
            next_page: null,
          }),
        ),
      ],
    });
    renderWatch(<WatchApp />);
    expect(screen.getByRole('status')).toHaveTextContent('Loading…');
    expect(await screen.findByText(/still fetching its videos/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Blender' }));
    expect(await screen.findByText(/still fetching this channel's videos/)).toBeInTheDocument();
  });

  it('shows when a video was posted and sorts a channel by date', async () => {
    const sorts: string[] = [];
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', ({ request }) => {
          const sort = new URL(request.url).searchParams.get('sort') ?? '';
          sorts.push(sort);
          return HttpResponse.json({
            channel: { ...CATALOG.channels[0], synced: true },
            videos: [
              {
                ...video('aqz-KE-bpKQ', sort === 'oldest' ? 'The old one' : 'The new one'),
                published_at: sort === 'oldest' ? '2020-01-15T12:00:00Z' : '2026-09-15T12:00:00Z',
              },
            ],
            next_page: null,
          });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Blender' }));
    expect(await screen.findByText('The new one')).toBeInTheDocument();
    expect(screen.getByText('Posted Sep 15, 2026')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Oldest first' }));
    expect(await screen.findByText('The old one')).toBeInTheDocument();
    expect(screen.getByText('Posted Jan 15, 2020')).toBeInTheDocument();
    expect(sorts).toEqual(['newest', 'oldest']);
  });

  it('shows the description under the player, with its links', async () => {
    serve(me());
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByText('Big Buck Bunny'));
    const dialog = await screen.findByRole('dialog', { name: 'Big Buck Bunny' });
    expect(await within(dialog).findByText('About this video')).toBeInTheDocument();
    const link = within(dialog).getByRole('link', { name: 'https://example.com/plans' });
    expect(link).toHaveAttribute('href', 'https://example.com/plans');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    // The description is below the video: a button beside Close jumps to it.
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    await userEvent.click(within(dialog).getByRole('button', { name: 'Description ↓' }));
    expect(scrolled).toHaveBeenCalled();
    expect(document.getElementById('watch-description')).toHaveFocus();
  });

  it('sorts the home page videos from all channels by date', async () => {
    const sorts: string[] = [];
    serve(me());
    const first = video('aqz-KE-bpKQ', 'The new one');
    const second = video('YE7VzlLtp-4', 'The old one');
    const sortOf = (request: Request) => new URL(request.url).searchParams.get('sort') ?? '';
    const sorted = (sort: string) => (sort === 'oldest' ? [second, first] : [first, second]);
    server.use(
      http.get('/watch/api/v1/catalog', ({ request }) =>
        HttpResponse.json({ ...CATALOG, recent: sorted(sortOf(request)) }),
      ),
      // The list itself comes a page at a time, in the order asked for.
      http.get('/watch/api/v1/catalog/videos/recent', ({ request }) => {
        sorts.push(sortOf(request));
        return HttpResponse.json({ videos: sorted(sortOf(request)), next_page: null });
      }),
    );
    renderWatch(<WatchApp />);
    expect(await screen.findByRole('heading', { name: 'All videos' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Oldest first' }));
    await waitFor(() => {
      const titles = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
      expect(titles).toEqual(['The old one', 'The new one']);
    });
    expect(sorts).toEqual(['newest', 'oldest']);
  });

  it('shows how far a video was watched on its tile', async () => {
    serve(me(), {
      catalog: {
        ...CATALOG,
        recent: [
          { ...video('aqz-KE-bpKQ', 'Half done'), resume_seconds: 62 },
          { ...video('YE7VzlLtp-4', 'All done'), watched: true },
          video('dQw4w9WgXcQ', 'Untouched'),
        ],
      },
    });
    renderWatch(<WatchApp />);
    expect(await screen.findByText('Carries on from 1:02')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Carries on from 1:02' })).toHaveAttribute(
      'aria-valuenow',
      '50',
    );
    expect(screen.getByRole('progressbar', { name: 'Watched' })).toHaveAttribute(
      'aria-valuenow',
      '100',
    );
    expect(screen.getAllByRole('progressbar')).toHaveLength(2);
  });

  it('stars a favorite, and lists favorites and watched-before on their own tabs', async () => {
    const sent: unknown[] = [];
    serve(me(), {
      catalog: {
        ...CATALOG,
        favorites: [{ ...video('YE7VzlLtp-4', 'My favorite'), favorite: true }],
        history: [video('dQw4w9WgXcQ', 'Seen it')],
      },
      extra: [
        http.post('/watch/api/v1/favorites', async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json({ favorite: true });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    const star = await screen.findByRole('button', { name: 'Add Big Buck Bunny to favorites' });
    expect(star).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(star);
    await waitFor(() => {
      expect(sent).toEqual([{ video_id: 'aqz-KE-bpKQ', favorite: true }]);
    });
    await userEvent.click(screen.getByRole('tab', { name: 'Favorites (1)' }));
    expect(screen.getByText('My favorite')).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Take My favorite out of favorites' }),
    ).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(screen.getByRole('tab', { name: 'Watch History (1)' }));
    expect(screen.getByText('Seen it')).toBeInTheDocument();
  });

  it('changes one tile in place, without fetching a long list again', async () => {
    let listRequests = 0;
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', () => {
          listRequests += 1;
          return HttpResponse.json({
            channel: { ...CATALOG.channels[0], synced: true },
            videos: [video('aqz-KE-bpKQ', 'One'), video('YE7VzlLtp-4', 'Two')],
            next_page: null,
          });
        }),
        http.post('/watch/api/v1/favorites', () => HttpResponse.json({ favorite: true })),
        http.post('/watch/api/v1/removed', () =>
          HttpResponse.json({ notice: { code: 'watch.removed.done', message: 'Hidden.' } }),
        ),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Blender' }));

    await userEvent.click(await screen.findByRole('button', { name: 'Add One to favorites' }));
    expect(
      await screen.findByRole('button', { name: 'Take One out of favorites' }),
    ).toHaveAttribute('aria-pressed', 'true');

    await userEvent.click(screen.getByRole('button', { name: 'Manage' }));
    await userEvent.click(screen.getByRole('button', { name: 'Hide Two' }));
    await waitFor(() => {
      expect(screen.queryByText('Two')).not.toBeInTheDocument();
    });
    expect(screen.getByText('One')).toBeInTheDocument();
    expect(listRequests).toBe(1);
  });

  it('opens the channel a "New for you" link names, once, and ignores anything else (internal #224)', async () => {
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', () =>
          HttpResponse.json({
            channel: { ...CATALOG.channels[0], synced: true },
            videos: [video('aqz-KE-bpKQ', 'One')],
            next_page: null,
          }),
        ),
      ],
    });
    window.history.replaceState(null, '', '/watch#channel=UC1');
    renderWatch(<WatchApp />);

    expect(await screen.findByRole('heading', { name: 'Blender', level: 2 })).toBeInTheDocument();
    expect(window.location.hash).toBe('');
  });

  it('stays on the home page for a link to something not approved', async () => {
    serve(me());
    window.history.replaceState(null, '', '/watch#channel=UCnotmine');
    renderWatch(<WatchApp />);

    expect(await screen.findByText('Big Buck Bunny')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Blender', level: 2 })).not.toBeInTheDocument();
  });

  it('shows the channel banner and icon at the top of a channel', async () => {
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/channels/:id', () =>
          HttpResponse.json({
            channel: {
              ...CATALOG.channels[0],
              thumbnail_url: 'https://yt3.ggpht.com/icon',
              banner_url: 'https://yt3.ggpht.com/banner',
              synced: true,
            },
            videos: [video('aqz-KE-bpKQ', 'One')],
            next_page: null,
          }),
        ),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Blender' }));
    expect(await screen.findByText('One')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Blender', level: 2 })).toBeInTheDocument();
    expect(screen.getByTestId('watch-channel-banner').getAttribute('src')).toMatch(
      /^https:\/\/yt3\.ggpht\.com\/banner=w1707/,
    );
  });

  it('searches my videos, and says when nothing matches', async () => {
    serve(me(), {
      extra: [
        http.get('/watch/api/v1/catalog/search', ({ request }) => {
          const q = new URL(request.url).searchParams.get('q');
          return HttpResponse.json({
            videos: q === 'bunny' ? [video('aqz-KE-bpKQ', 'Bunny result')] : [],
            next_page: null,
          });
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.type(await screen.findByLabelText('Search'), 'bunny');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('Bunny result')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Back to my videos' }));
    await userEvent.type(screen.getByLabelText('Search'), 'zzz');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('Nothing found.')).toBeInTheDocument();
  });

  it('hides YouTube search when it is switched off', async () => {
    serve(me({ search: { ...search, enabled: false } }));
    renderWatch(<WatchApp />);
    await screen.findByText('Big Buck Bunny');
    expect(screen.queryByRole('button', { name: 'Search YouTube' })).not.toBeInTheDocument();
  });

  it('labels saved results, asks for a video, and plays an approved result', async () => {
    const answer: SearchResponse = {
      source: 'saved',
      search: { ...search, live_available: false, reason: 'quota_exhausted' },
      results: [
        {
          video_id: 'dQw4w9WgXcQ',
          title: 'Robots',
          channel_id: 'UC2',
          channel_title: 'Other',
          thumbnail_url: null,
          published_at: null,
          approved: false,
          requested: false,
          channel_requested: false,
        },
        {
          video_id: 'aqz-KE-bpKQ',
          title: 'Approved bunny',
          channel_id: 'UC1',
          channel_title: 'Blender',
          thumbnail_url: null,
          published_at: null,
          approved: true,
          requested: false,
          channel_requested: false,
        },
      ],
    };
    const asked: unknown[] = [];
    serve(me(), {
      extra: [
        http.post('/watch/api/v1/youtube-search', () => HttpResponse.json(answer)),
        http.post('/watch/api/v1/requests', async ({ request }) => {
          asked.push(await request.json());
          return HttpResponse.json(
            {
              notice: {
                code: 'watch.request.sent',
                text: 'Request sent.',
                params: {},
                level: 'success',
              },
            },
            { status: 201 },
          );
        }),
      ],
    });
    renderWatch(<WatchApp />);
    await userEvent.click(await screen.findByRole('button', { name: 'Search YouTube' }));
    await userEvent.type(screen.getByLabelText('Search'), 'robots');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText(/Saved results from the last 5 day/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Ask to watch' }));
    await waitFor(() => {
      expect(asked).toEqual([{ kind: 'video', target_id: 'dQw4w9WgXcQ' }]);
    });
    expect(await screen.findByText(/Request sent/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Watch' }));
    expect(await screen.findByRole('dialog', { name: 'Approved bunny' })).toBeInTheDocument();
  });
});
