import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { Home, KnownHome, NowAndNext, RequestsAnswer, ServiceTile } from './api';
import { KidsApp } from './KidsApp';

const NO_REQUESTS: RequestsAnswer = { recent: [], requests: [], youtube_waiting: 0 };

beforeEach(() => {
  server.use(http.get('/kids/api/v1/requests', () => HttpResponse.json(NO_REQUESTS)));
});

const SCHOOL: NowAndNext = {
  now: { kind: 'schedules', schedules: [{ name: 'School', blocks: ['Games', 'Video'] }] },
  holiday: null,
  shifted: false,
  // 3:00 PM in New York.
  until: '2026-10-09T19:00:00Z',
  next: { kind: 'schedules', schedules: [{ name: 'Free time', blocks: [] }] },
};

const YOUTUBE: ServiceTile = {
  key: 'youtube',
  name: 'YouTube',
  content_type: 'video',
  url: '/watch',
  external: false,
  blocked: null,
  new: 0,
};

const CRUNCHYROLL: ServiceTile = {
  key: 'crunchyroll',
  name: 'Crunchyroll',
  content_type: 'streaming',
  url: 'https://www.crunchyroll.com/',
  external: true,
  blocked: null,
  new: 0,
};

function home(over: Partial<KnownHome> = {}): KnownHome {
  return {
    known: true,
    person: 'Alex',
    device: { name: "Alex's tablet", status: 'filtered', group: null },
    time_zone: 'America/New_York',
    rules: SCHOOL,
    tiles: [YOUTUBE, CRUNCHYROLL],
    news_unseen: 0,
    alerts: { offered: false, public_key: null, subscribed: false },
    ...over,
  };
}

function serve(body: Home) {
  server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(body)));
}

function rules(now: NowAndNext['now'], over: Partial<NowAndNext> = {}): NowAndNext {
  return { now, holiday: null, shifted: false, until: null, next: null, ...over };
}

describe('KidsApp', () => {
  it('greets the person and names the device and how it is treated', async () => {
    serve(home());
    renderWatch(<KidsApp />);

    expect(await screen.findByRole('heading', { level: 1, name: 'Hi, Alex' })).toBeInTheDocument();
    expect(screen.getByText("Alex's tablet")).toBeInTheDocument();
    expect(screen.getByText('Filtered')).toBeInTheDocument();
  });

  it('says what applies now, until when, what it blocks and what is next, in the household time zone', async () => {
    serve(home());
    renderWatch(<KidsApp />);

    const card = await screen.findByRole('region', { name: 'Right now' });
    expect(within(card).getByText('School until 3:00 PM')).toBeInTheDocument();
    expect(within(card).getByText('Games and Video are blocked.')).toBeInTheDocument();
    expect(within(card).getByText('Next: Free time at 3:00 PM')).toBeInTheDocument();
  });

  it('uses the singular for one blocked category and says when a parent shifted the mode', async () => {
    serve(
      home({
        rules: rules(
          { kind: 'schedules', schedules: [{ name: 'Homework', blocks: ['Games'] }] },
          { shifted: true, until: '2026-10-09T20:30:00Z', next: { kind: 'none', schedules: [] } },
        ),
      }),
    );
    renderWatch(<KidsApp />);

    expect(await screen.findByText('Homework until 4:30 PM')).toBeInTheDocument();
    expect(screen.getByText('Games is blocked.')).toBeInTheDocument();
    expect(screen.getByText('A parent changed this for now.')).toBeInTheDocument();
    expect(screen.getByText('Next: this ends at 4:30 PM')).toBeInTheDocument();
  });

  it('names the holiday when weekend rules apply, but not while paused (internal #276)', async () => {
    const snowDay = { id: 1, name: 'Snow Day', day_type: 'sun' as const };
    serve(home({ rules: rules({ kind: 'none', schedules: [] }, { holiday: snowDay }) }));
    const first = renderWatch(<KidsApp />);

    expect(await screen.findByText("It's Snow Day, so weekend rules apply.")).toBeInTheDocument();
    first.unmount();

    serve(home({ rules: rules({ kind: 'paused', schedules: [] }, { holiday: snowDay }) }));
    renderWatch(<KidsApp />);
    expect(await screen.findByText('Paused by a parent')).toBeInTheDocument();
    expect(screen.queryByText(/weekend rules apply/)).toBeNull();
  });

  it('warns that the internet turns off before a lockout starts', async () => {
    serve(
      home({
        rules: rules(
          { kind: 'none', schedules: [] },
          {
            until: '2026-10-10T01:00:00Z',
            next: { kind: 'lockout', schedules: [{ name: 'Bedtime', blocks: [] }] },
          },
        ),
      }),
    );
    renderWatch(<KidsApp />);

    expect(await screen.findByText('No schedule right now until 9:00 PM')).toBeInTheDocument();
    expect(
      screen.getByText('Next: Bedtime at 9:00 PM. The internet turns off.'),
    ).toBeInTheDocument();
  });

  it('explains a lockout, a pause and a device that is not filtered', async () => {
    serve(
      home({
        rules: rules({ kind: 'lockout', schedules: [{ name: 'Bedtime', blocks: [] }] }),
      }),
    );
    const first = renderWatch(<KidsApp />);
    expect(await screen.findByText('Bedtime')).toBeInTheDocument();
    expect(screen.getByText('The internet is off.')).toBeInTheDocument();
    first.unmount();

    serve(
      home({
        device: { name: 'Tablet', status: 'paused', group: null },
        rules: rules({ kind: 'paused', schedules: [] }),
        tiles: [],
      }),
    );
    const second = renderWatch(<KidsApp />);
    expect(await screen.findByText('Paused by a parent')).toBeInTheDocument();
    expect(screen.getByText('Paused')).toBeInTheDocument();
    second.unmount();

    serve(
      home({
        person: null,
        device: { name: 'Laptop', status: 'not_filtered', group: null },
        rules: rules({ kind: 'not_filtered', schedules: [] }),
        tiles: [],
      }),
    );
    renderWatch(<KidsApp />);
    expect(await screen.findByText("This device isn't filtered")).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { level: 1, name: 'OptiGate Kids Dashboard' }),
    ).toBeInTheDocument();
  });

  it('links each service tile to the right place', async () => {
    serve(home());
    renderWatch(<KidsApp />);

    const tiles = await screen.findByRole('region', { name: 'Your services' });
    expect(within(tiles).getByRole('link', { name: 'Open YouTube' })).toHaveAttribute(
      'href',
      '/watch',
    );
    const crunchyroll = within(tiles).getByRole('link', {
      name: 'Open Crunchyroll (its own site)',
    });
    expect(crunchyroll).toHaveAttribute('href', 'https://www.crunchyroll.com/');
    expect(crunchyroll).toHaveAttribute('rel', 'noopener noreferrer');
    // A service's own site opens beside the Kids Dashboard, not over it.
    expect(crunchyroll).toHaveAttribute('target', '_blank');
    expect(within(tiles).getByRole('link', { name: 'Open YouTube' })).not.toHaveAttribute('target');
    expect(within(tiles).getByText('Videos')).toBeInTheDocument();
    expect(within(tiles).getByText('Shows')).toBeInTheDocument();
  });

  it('shows a blocked service with the reason and no link', async () => {
    serve(home({ tiles: [{ ...YOUTUBE, blocked: { kind: 'schedule', name: 'School' } }] }));
    renderWatch(<KidsApp />);

    const tiles = await screen.findByRole('region', { name: 'Your services' });
    expect(within(tiles).getByText('Blocked during School')).toBeInTheDocument();
    expect(within(tiles).queryByRole('link')).not.toBeInTheDocument();
  });

  it('shows every service as off, with no link, while the internet is off', async () => {
    serve(home({ tiles: [{ ...YOUTUBE, blocked: { kind: 'off', name: '' } }] }));
    renderWatch(<KidsApp />);

    const tiles = await screen.findByRole('region', { name: 'Your services' });
    expect(within(tiles).getByText('Off right now')).toBeInTheDocument();
    expect(within(tiles).queryByRole('link')).not.toBeInTheDocument();
  });

  it('says so when no service is turned on', async () => {
    serve(home({ tiles: [] }));
    renderWatch(<KidsApp />);

    expect(await screen.findByText(/No services are turned on for you yet/)).toBeInTheDocument();
  });

  it('tells an unknown device to show the page to a parent', async () => {
    serve({ known: false });
    renderWatch(<KidsApp />);

    expect(
      await screen.findByRole('heading', { level: 1, name: "This device isn't set up yet" }),
    ).toBeInTheDocument();
    expect(screen.queryByText('Your services')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Something not working?' })).toHaveAttribute(
      'href',
      '/',
    );
  });

  it('still offers the Troubleshooting Page when the dashboard cannot be reached', async () => {
    server.use(http.get('/kids/api/v1/home', () => HttpResponse.json({}, { status: 500 })));
    renderWatch(<KidsApp />);

    expect(await screen.findByRole('alert', {}, { timeout: 5000 })).toHaveTextContent(
      "The Kids Dashboard can't be reached right now.",
    );
    expect(screen.getByRole('link', { name: 'Something not working?' })).toBeInTheDocument();
  });
});
