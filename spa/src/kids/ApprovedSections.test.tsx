import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { ApprovedItem, ApprovedSection, KnownHome, NewsItem, RequestsAnswer } from './api';
import { KidsApp } from './KidsApp';

const CH = 'UC_x5XG1OV2P6uZZ5FSM9Ttw';

const HOME: KnownHome = {
  known: true,
  person: 'Alex',
  device: { name: 'Tablet', status: 'filtered', group: null },
  time_zone: 'America/New_York',
  rules: {
    now: { kind: 'none', schedules: [] },
    holiday: null,
    shifted: false,
    until: null,
    next: null,
  },
  tiles: [],
  news_unseen: 0,
  alerts: { offered: false, public_key: null, subscribed: false },
};

const NO_REQUESTS: RequestsAnswer = { recent: [], requests: [], youtube_waiting: 0 };

const YOUTUBE: ApprovedSection = {
  integration: 'youtube',
  service: 'YouTube',
  counts: [
    { kind: 'channel', count: 2 },
    { kind: 'video', count: 0 },
  ],
  url: '/watch',
  external: false,
  blocked: null,
};

const CRUNCHYROLL: ApprovedSection = {
  integration: 'crunchyroll',
  service: 'Crunchyroll',
  counts: [{ kind: 'show', count: 1 }],
  url: 'https://www.crunchyroll.com/',
  external: true,
  blocked: null,
};

const BLENDER: ApprovedItem = {
  integration: 'youtube',
  kind: 'channel',
  target_id: CH,
  title: 'Blender Guru',
  thumbnail_url: 'https://yt3.ggpht.com/blender.jpg',
  notes: ['live'],
  link: `/watch#channel=${CH}`,
  external: false,
  hidden: false,
};

const ART: ApprovedItem = {
  ...BLENDER,
  target_id: 'UCaaaaaaaaaaaaaaaaaaaaaa',
  title: 'Art Club',
  notes: [],
  link: null,
  hidden: true,
};

const SPY: ApprovedItem = {
  integration: 'crunchyroll',
  kind: 'show',
  target_id: 'GYE5K0XVR',
  title: 'Spy x Family',
  thumbnail_url: null,
  notes: [],
  link: 'https://www.crunchyroll.com/series/GYE5K0XVR',
  external: true,
  hidden: false,
};

const NEW_CHANNEL: NewsItem = {
  id: 1,
  integration: 'youtube',
  service: 'YouTube',
  kind: 'channel',
  target_id: CH,
  title: 'Blender Guru',
  thumbnail_url: null,
  note: null,
  created_at: '2026-10-15T20:12:00Z',
  seen: false,
  link: `/watch#channel=${CH}`,
  external: false,
};

interface Served {
  sections?: ApprovedSection[];
  pages?: Record<string, ApprovedItem[][]>;
  news?: NewsItem[];
  calls?: string[];
}

function serve({ sections = [YOUTUBE, CRUNCHYROLL], pages = {}, news = [], calls = [] }: Served) {
  server.use(
    http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)),
    http.get('/kids/api/v1/requests', () => HttpResponse.json(NO_REQUESTS)),
    http.get('/kids/api/v1/news', () => HttpResponse.json({ items: news })),
    http.post('/kids/api/v1/news/seen', () => HttpResponse.json({ ok: true })),
    http.get('/kids/api/v1/approved', () => HttpResponse.json({ sections })),
    http.get('/kids/api/v1/approved/:integration/:kind', ({ params, request }) => {
      const key = `${String(params.integration)}/${String(params.kind)}`;
      const page = Number(new URL(request.url).searchParams.get('page') ?? '0');
      const all = pages[key] ?? [];
      calls.push(`get ${key} ${String(page)}`);
      return HttpResponse.json({
        items: all[page] ?? [],
        next_page: page + 1 < all.length ? page + 1 : null,
      });
    }),
    http.post('/kids/api/v1/approved/:action', async ({ params, request }) => {
      const body = (await request.json()) as { target_id: string };
      calls.push(
        `${String(params.action)} ${body.target_id} ${request.headers.get('X-OptiGate-Kids') ?? ''}`,
      );
      return HttpResponse.json({ notice: { code: 'kids.approved.removed', text: '', params: {} } });
    }),
  );
}

async function openMine() {
  renderWatch(<KidsApp />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: /^My Content/ }));
  await screen.findByRole('heading', { level: 2, name: 'My Content' });
  return user;
}

describe('What is approved for me', () => {
  it('shows one closed section per service with its counts, loading nothing until opened', async () => {
    const calls: string[] = [];
    serve({ calls });
    await openMine();

    expect(screen.getByRole('button', { name: /YouTube 2 channels, 0 videos/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    expect(screen.getByRole('button', { name: /Crunchyroll 1 show/ })).toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it('lists the items when a section is opened, hidden ones marked, new ones marked', async () => {
    serve({ pages: { 'youtube/channel': [[ART, BLENDER]] }, news: [NEW_CHANNEL] });
    const user = await openMine();

    await user.click(screen.getByRole('button', { name: /YouTube/ }));
    const list = await screen.findByRole('list', { name: 'Channels' });
    const [art, blender] = within(list).getAllByRole('listitem');
    if (!art || !blender) throw new Error('two channels expected');

    expect(within(art).getByText('Hidden')).toBeInTheDocument();
    expect(art.querySelector('img')).toHaveStyle({ opacity: 0.5 });
    expect(blender.querySelector('img')).toHaveStyle({ opacity: 1 });
    expect(within(art).queryByRole('link')).not.toBeInTheDocument();
    expect(
      within(art).getByRole('button', { name: 'Put Art Club back on your list' }),
    ).toBeVisible();
    expect(within(blender).getByRole('link', { name: 'Blender Guru' })).toHaveAttribute(
      'href',
      BLENDER.link,
    );
    expect(within(blender).getByText('New')).toBeInTheDocument();
    expect(within(blender).getByText('Live streams')).toBeInTheDocument();
    expect(screen.getByText('Nothing yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Ask for it on the Watch page/ })).toHaveAttribute(
      'href',
      '/watch',
    );
  });

  it('opens a show on the service own site in a new tab', async () => {
    serve({ pages: { 'crunchyroll/show': [[SPY]] } });
    const user = await openMine();

    await user.click(screen.getByRole('button', { name: /Crunchyroll/ }));
    const show = await screen.findByRole('link', { name: 'Spy x Family' });

    expect(show).toHaveAttribute('target', '_blank');
    expect(show).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('removes an item and puts one back, marked as the Kids Dashboard', async () => {
    const calls: string[] = [];
    serve({ pages: { 'youtube/channel': [[ART, BLENDER]] }, calls });
    const user = await openMine();
    await user.click(screen.getByRole('button', { name: /YouTube/ }));

    await user.click(
      await screen.findByRole('button', { name: 'Remove Blender Guru from your list' }),
    );
    await user.click(screen.getByRole('button', { name: 'Put Art Club back on your list' }));

    await waitFor(() => {
      expect(calls.filter((call) => !call.startsWith('get'))).toEqual([
        `remove ${CH} 1`,
        'put-back UCaaaaaaaaaaaaaaaaaaaaaa 1',
      ]);
    });
  });

  it('says a blocked service is blocked and offers no links into it', async () => {
    serve({
      sections: [{ ...YOUTUBE, blocked: { kind: 'schedule', name: 'Bedtime' } }],
      pages: { 'youtube/channel': [[BLENDER]] },
    });
    const user = await openMine();

    expect(screen.getByText('Blocked during Bedtime')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /YouTube/ }));

    expect(await screen.findByText('Blender Guru')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Blender Guru' })).not.toBeInTheDocument();
    expect(screen.getByText("You can't open these right now.")).toBeInTheDocument();
  });

  it('loads a long list a page at a time', async () => {
    const calls: string[] = [];
    serve({
      sections: [CRUNCHYROLL],
      pages: { 'crunchyroll/show': [[SPY], [{ ...SPY, target_id: 'G2', title: 'Bocchi' }]] },
      calls,
    });
    const user = await openMine();
    await user.click(screen.getByRole('button', { name: /Crunchyroll/ }));
    await screen.findByText('Spy x Family');

    await user.click(screen.getByRole('button', { name: 'Show more' }));

    expect(await screen.findByText('Bocchi')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show more' })).not.toBeInTheDocument();
    expect(calls).toEqual(['get crunchyroll/show 0', 'get crunchyroll/show 1']);
  });

  it('shows no section at all when nothing is on for the person', async () => {
    serve({ sections: [] });
    renderWatch(<KidsApp />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /^My Content/ }));
    await screen.findByText(/Nothing new yet/);

    await waitFor(() => {
      expect(
        screen.queryByRole('heading', { level: 2, name: 'My Content' }),
      ).not.toBeInTheDocument();
    });
  });
});
