/** Discord on the Kids Dashboard, step B5b of internal #140 (mockup approved
 *  2026-11-27): the tile's browser note and approved count, a refused
 *  server in "Blocked lately", and what to do once a parent says yes. */
import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { KidRequest, KnownHome, RecentBlock, RequestsAnswer, ServiceTile } from '@/kids/api';
import { KidsApp } from '@/kids/KidsApp';
import { RecentBlocks, RequestsScreen } from '@/kids/RequestsScreen';
import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

const DISCORD: ServiceTile = {
  key: 'discord',
  name: 'Discord',
  content_type: 'chat',
  url: 'https://discord.com/app',
  external: true,
  blocked: null,
  new: 0,
  count: 2,
};

function refused(id: number, over: Partial<RecentBlock> = {}): RecentBlock {
  return {
    id,
    site: 'discord.com',
    show: 'Pixel Club',
    cause: { kind: 'integration', integration: 'discord', name: 'Pixel Club', detail: 'join' },
    ask: 'can',
    ...over,
  };
}

function asked(over: Partial<KidRequest> = {}): KidRequest {
  return {
    id: 9,
    site: 'discord.com',
    show: 'Gaming Hub',
    state: 'approved',
    asked_at: '2026-11-27T17:00:00Z',
    answered_at: '2026-11-27T18:00:00Z',
    integration: 'discord',
    ...over,
  };
}

function serveRequests(body: Partial<RequestsAnswer>) {
  server.use(
    http.get('/kids/api/v1/requests', () =>
      HttpResponse.json({ recent: [], requests: [], youtube_waiting: 0, ...body }),
    ),
  );
}

function serveAccount(body: object) {
  server.use(http.get('/kids/api/v1/discord/account', () => HttpResponse.json(body)));
}

function serveHome(tiles: ServiceTile[]) {
  const home: KnownHome = {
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
    tiles,
    news_unseen: 0,
    alerts: { offered: false, public_key: null, subscribed: false },
  };
  server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(home)));
}

describe('Discord on the Kids Dashboard', () => {
  it('says under the tile to use Chrome, and how many servers are approved', async () => {
    serveRequests({});
    serveAccount({ available: false, account: null });
    serveHome([DISCORD]);
    renderWatch(<KidsApp />);

    const tiles = await screen.findByRole('region', { name: 'Your services' });
    expect(within(tiles).getByText(/Use Discord in Chrome/)).toBeInTheDocument();
    expect(within(tiles).getByText('Servers a parent has said yes to: 2')).toBeInTheDocument();
  });

  it('lists a refused join and a refused preview, naming an unnamed server', async () => {
    serveRequests({
      recent: [
        refused(1),
        refused(2, {
          show: null,
          cause: { kind: 'integration', integration: 'discord', name: '', detail: 'preview' },
          ask: 'waiting',
        }),
      ],
    });
    renderWatch(<RecentBlocks />);

    const recent = await screen.findByRole('region', { name: 'Recently blocked on this device' });
    expect(within(recent).getByText('Pixel Club')).toBeInTheDocument();
    expect(
      within(recent).getByText("Discord server · not one you're allowed yet"),
    ).toBeInTheDocument();
    expect(within(recent).getByRole('button', { name: /Pixel Club/ })).toBeInTheDocument();
    expect(within(recent).getByText('A Discord server')).toBeInTheDocument();
    expect(within(recent).getByText('Opened from Discover · not allowed yet')).toBeInTheDocument();
    expect(within(recent).queryByText('discord.com')).not.toBeInTheDocument();
  });

  it('says to try the invite again once a parent says yes, and only then', async () => {
    serveRequests({
      requests: [asked(), asked({ id: 10, show: 'Art Corner', state: 'waiting' })],
    });
    renderWatch(<RequestsScreen />);

    expect(await screen.findByText('Gaming Hub')).toBeInTheDocument();
    expect(screen.getAllByText('Try the invite again')).toHaveLength(1);
  });

  it('offers to connect Discord, leading to the box', async () => {
    serveRequests({});
    serveAccount({ available: true, account: null });
    serveHome([DISCORD]);
    renderWatch(<KidsApp />);

    const card = await screen.findByRole('region', { name: 'Discord' });
    expect(within(card).getByText(/so a parent can see which servers/)).toBeInTheDocument();
    expect(within(card).getByRole('link', { name: 'Connect Discord' })).toHaveAttribute(
      'href',
      '/kids/api/v1/discord/connect',
    );
  });

  it('names the connected account, or asks to connect again', async () => {
    serveRequests({});
    const checked = new Date().toISOString();
    serveAccount({
      available: true,
      account: {
        name: 'pixelfan',
        connected_at: checked,
        checked_at: checked,
        reconnect_needed: false,
      },
    });
    serveHome([DISCORD]);
    const { unmount } = renderWatch(<KidsApp />);
    expect(await screen.findByText('Connected as pixelfan · checked today')).toBeInTheDocument();
    unmount();

    serveAccount({
      available: true,
      account: {
        name: 'pixelfan',
        connected_at: checked,
        checked_at: checked,
        reconnect_needed: true,
      },
    });
    renderWatch(<KidsApp />);
    expect(await screen.findByRole('link', { name: 'Connect again' })).toBeInTheDocument();
  });

  it('says how a connect ended, then takes it off the address', async () => {
    window.history.replaceState(null, '', '/kids?discord=connected');
    serveRequests({});
    serveAccount({ available: true, account: null });
    serveHome([DISCORD]);
    renderWatch(<KidsApp />);

    expect(await screen.findByText('Discord connected.')).toBeInTheDocument();
    expect(window.location.search).toBe('');
  });

  it('shows nothing about connecting while it is not possible', async () => {
    serveRequests({});
    serveAccount({ available: false, account: null });
    serveHome([DISCORD]);
    renderWatch(<KidsApp />);

    await screen.findByText(/Use Discord in Chrome/);
    expect(screen.queryByRole('link', { name: 'Connect Discord' })).not.toBeInTheDocument();
  });
});
