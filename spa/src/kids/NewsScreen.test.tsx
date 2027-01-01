import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';
import { makeTestQueryClient } from '@/test/renderWithProviders';

import { kidsKeys, type KnownHome, type NewsItem, type RequestsAnswer } from './api';
import { KidsApp } from './KidsApp';
import { NewsScreen } from './NewsScreen';

const NO_REQUESTS: RequestsAnswer = { recent: [], requests: [], youtube_waiting: 0 };

const CHANNEL: NewsItem = {
  id: 2,
  integration: 'youtube',
  service: 'YouTube',
  kind: 'channel',
  target_id: 'UC_x5XG1OV2P6uZZ5FSM9Ttw',
  title: 'Blender Guru',
  thumbnail_url: 'https://yt3.ggpht.com/blender.jpg',
  note: 'One hour a day',
  // 4:12 PM in New York.
  created_at: '2026-10-15T20:12:00Z',
  seen: false,
  link: '/watch#channel=UC_x5XG1OV2P6uZZ5FSM9Ttw',
  external: false,
};

const SHOW: NewsItem = {
  id: 1,
  integration: 'crunchyroll',
  service: 'Crunchyroll',
  kind: 'show',
  target_id: 'GYE5K0XVR',
  title: 'Spy x Family',
  thumbnail_url: null,
  note: null,
  created_at: '2026-10-14T20:00:00Z',
  seen: true,
  link: 'https://www.crunchyroll.com/series/GYE5K0XVR',
  external: true,
};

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
  tiles: [
    {
      key: 'youtube',
      name: 'YouTube',
      content_type: 'video',
      url: '/watch',
      external: false,
      blocked: null,
      new: 1,
    },
  ],
  news_unseen: 1,
  alerts: { offered: false, public_key: null, subscribed: false },
};

function serve(items: NewsItem[], calls: string[] = []) {
  server.use(
    http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)),
    http.get('/kids/api/v1/requests', () => HttpResponse.json(NO_REQUESTS)),
    http.get('/kids/api/v1/news', () => HttpResponse.json({ items })),
    http.get('/kids/api/v1/approved', () => HttpResponse.json({ sections: [] })),
    http.post('/kids/api/v1/news/seen', ({ request }) => {
      calls.push(`seen ${request.headers.get('X-OptiGate-Kids') ?? ''}`);
      return HttpResponse.json({ ok: true });
    }),
    http.post('/kids/api/v1/news/clear', () => {
      calls.push('clear');
      return HttpResponse.json({ ok: true });
    }),
  );
}

async function openNews() {
  renderWatch(<KidsApp />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: 'My Content, something new' }));
  return user;
}

describe('My Content: New', () => {
  it('badges the section bar and the service tile with what is unseen', async () => {
    serve([CHANNEL]);
    renderWatch(<KidsApp />);

    const tab = await screen.findByRole('button', { name: 'My Content, something new' });
    expect(tab).toHaveTextContent('My Content');
    expect(within(tab).getByText('!')).toBeVisible();
    const tiles = screen.getByRole('region', { name: 'Your services' });
    expect(within(tiles).getByText('1 new')).toBeInTheDocument();
  });

  it('shows no mark when nothing is new', async () => {
    server.use(http.get('/kids/api/v1/home', () => HttpResponse.json({ ...HOME, news_unseen: 0 })));
    renderWatch(<KidsApp />);

    const tab = await screen.findByRole('button', { name: 'My Content' });
    expect(tab).not.toHaveTextContent('!');
  });

  it('lists what a parent approved, newest first, in plain words with the time in the household zone', async () => {
    serve([CHANNEL, SHOW]);
    await openNews();

    expect(await screen.findByRole('heading', { level: 2, name: 'New' })).toBeInTheDocument();
    const [first, second] = screen.getAllByRole('listitem');
    if (!first || !second) throw new Error('two entries expected');
    expect(first).toHaveTextContent('A parent said yes to: Blender Guru');
    expect(first).toHaveTextContent('4:12 PM');
    expect(first).toHaveTextContent('A parent wrote: "One hour a day"');
    expect(within(first).getByText('New')).toBeInTheDocument();
    expect(second).toHaveTextContent('Spy x Family is now available');
    expect(within(second).queryByText('New')).not.toBeInTheDocument();
  });

  it("shows an entry's picture", async () => {
    serve([CHANNEL]);
    await openNews();

    const entry = await screen.findByRole('listitem');
    const picture = entry.querySelector('img');
    expect(picture).toHaveAttribute('src', CHANNEL.thumbnail_url);
    expect(picture).toHaveStyle({ width: '72px', height: '40px' });
  });

  it('links each entry to the thing, opening a service own site in a new tab', async () => {
    serve([CHANNEL, SHOW]);
    await openNews();

    const channel = await screen.findByRole('link', { name: /Blender Guru/ });
    expect(channel).toHaveAttribute('href', CHANNEL.link);
    expect(channel).not.toHaveAttribute('target');
    const show = screen.getByRole('link', { name: /Spy x Family/ });
    expect(show).toHaveAttribute('target', '_blank');
    expect(show).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('marks the list seen once when it is opened', async () => {
    const calls: string[] = [];
    serve([CHANNEL], calls);
    await openNews();

    await waitFor(() => {
      expect(calls).toEqual(['seen 1']);
    });
  });

  it('marks news that arrives while the screen is open seen too (internal #463)', async () => {
    const calls: string[] = [];
    serve([CHANNEL], calls);
    const queryClient = makeTestQueryClient();
    render(
      <QueryClientProvider client={queryClient}>
        <NewsScreen zone="America/New_York" />
      </QueryClientProvider>,
    );
    await waitFor(() => {
      expect(calls).toEqual(['seen 1']);
    });

    serve(
      [
        { ...CHANNEL, id: 3, target_id: 'UC_other', title: 'Another channel' },
        { ...CHANNEL, seen: true },
      ],
      calls,
    );
    await queryClient.invalidateQueries({ queryKey: kidsKeys.news });

    await waitFor(() => {
      expect(calls).toEqual(['seen 1', 'seen 1']);
    });
  });

  it('clears the list', async () => {
    const calls: string[] = [];
    serve([SHOW], calls);
    renderWatch(<KidsApp />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'My Content, something new' }));
    await screen.findByText('Spy x Family is now available');

    serve([], calls);
    await user.click(screen.getByRole('button', { name: 'Clear all' }));

    expect(await screen.findByText(/Nothing new yet/)).toBeInTheDocument();
    expect(calls).toEqual(['clear']);
  });
});
