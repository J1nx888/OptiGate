/** Amazon Kindle on the Kids Dashboard, step B5 of internal #612 (mockup approved
 *  2026-11-30). */
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type {
  ApprovedItem,
  KnownHome,
  NewsItem,
  RecentBlock,
  RequestsAnswer,
  ServiceTile,
} from '@/kids/api';
import { KidsApp } from '@/kids/KidsApp';
import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

const ASIN = 'B0TESTBK0E';
const COVER = `https://m.media-amazon.com/images/P/${ASIN}.01._SCLZZZZZZZ_SX500_.jpg`;
const READER = `https://read.amazon.com/?asin=${ASIN}`;

const TILE: ServiceTile = {
  key: 'kindle',
  name: 'Amazon Kindle',
  content_type: 'books',
  url: 'https://read.amazon.com/kindle-library',
  external: true,
  blocked: null,
  new: 1,
  count: 3,
};

const HOME: KnownHome = {
  known: true,
  person: 'Alex',
  device: { name: "Alex's tablet", status: 'filtered', group: null },
  time_zone: 'America/New_York',
  rules: {
    now: { kind: 'none', schedules: [] },
    holiday: null,
    shifted: false,
    until: null,
    next: null,
  },
  tiles: [TILE],
  news_unseen: 1,
  alerts: { offered: false, public_key: null, subscribed: false },
};

const BOOK: ApprovedItem = {
  integration: 'kindle',
  kind: 'book',
  target_id: ASIN,
  title: 'River of Stones',
  thumbnail_url: COVER,
  notes: [],
  link: READER,
  external: true,
  hidden: false,
};

const NEWS: NewsItem = {
  id: 1,
  integration: 'kindle',
  service: 'Amazon Kindle',
  kind: 'book',
  target_id: ASIN,
  title: 'River of Stones',
  thumbnail_url: COVER,
  note: null,
  created_at: '2026-11-30T20:12:00Z',
  seen: true,
  link: READER,
  external: true,
};

function refused(id: number, show: string | null, detail: string): RecentBlock {
  return {
    id,
    site: 'read.amazon.com',
    show,
    cause: { kind: 'integration', integration: 'kindle', name: show ?? '', detail },
    ask: 'can',
  };
}

function serve(requests: Partial<RequestsAnswer> = {}) {
  server.use(
    http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)),
    http.get('/kids/api/v1/requests', () =>
      HttpResponse.json({ recent: [], requests: [], youtube_waiting: 0, ...requests }),
    ),
    http.get('/kids/api/v1/news', () => HttpResponse.json({ items: [NEWS] })),
    http.get('/kids/api/v1/approved', () =>
      HttpResponse.json({
        sections: [
          {
            integration: 'kindle',
            service: 'Amazon Kindle',
            counts: [{ kind: 'book', count: 1 }],
            url: TILE.url,
            external: true,
            blocked: null,
          },
        ],
      }),
    ),
    http.get('/kids/api/v1/approved/kindle/book', () =>
      HttpResponse.json({ items: [BOOK], next_page: null }),
    ),
  );
  renderWatch(<KidsApp />);
}

describe('Amazon Kindle on the Kids Dashboard', () => {
  it('has a Books tile, with how to read and how many are approved', async () => {
    serve();
    const tiles = await screen.findByRole('region', { name: 'Your services' });
    expect(within(tiles).getByText('Books')).toBeInTheDocument();
    expect(tiles.querySelector('svg[data-icon="book"]')).toBeInTheDocument();
    expect(within(tiles).getByText(/^Read your books in Chrome\./)).toBeInTheDocument();
    expect(within(tiles).getByText('Books a parent has said yes to: 3')).toBeInTheDocument();
  });

  it('offers a refused book and sample, named or not', async () => {
    serve({ recent: [refused(1, 'The Winter Fox', 'book'), refused(2, null, 'sample')] });
    await userEvent.click(await screen.findByRole('button', { name: 'Check' }));
    expect(await screen.findByText('The Winter Fox')).toBeInTheDocument();
    expect(screen.getByText("Kindle book · not one you're allowed yet")).toBeInTheDocument();
    expect(screen.getByText('A Kindle book')).toBeInTheDocument();
    expect(screen.getByText("Kindle sample · not one you're allowed yet")).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /^Ask a parent for/ })).toHaveLength(2);
  });

  it('says where an approved book is', async () => {
    serve({
      requests: [
        {
          id: 9,
          site: 'read.amazon.com',
          show: 'River of Stones',
          state: 'approved',
          asked_at: '2026-11-30T17:00:00Z',
          answered_at: '2026-11-30T18:00:00Z',
          integration: 'kindle',
        },
      ],
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Requests' }));
    expect(await screen.findByText('Open it from My Content')).toBeInTheDocument();
  });

  it('lists what is new and every approved book, with covers', async () => {
    serve();
    await userEvent.click(await screen.findByRole('button', { name: /^My Content/ }));
    expect(await screen.findByText('River of Stones is ready to read')).toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', { name: /Amazon Kindle 1 book/ }));
    const books = await screen.findByRole('list', { name: 'Books' });
    expect(within(books).getByRole('link', { name: 'River of Stones' })).toHaveAttribute(
      'href',
      READER,
    );
    expect(books.querySelector('img')).toHaveAttribute('src', COVER);
    const covers = document.querySelectorAll('li img');
    expect(covers).toHaveLength(2);
    for (const cover of covers) expect(cover).toHaveStyle({ width: '40px', height: '60px' });
  });
});
