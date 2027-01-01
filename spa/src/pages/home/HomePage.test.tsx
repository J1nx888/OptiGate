import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type { PendingDevice } from '@/api/endpoints/devices';
import type { ChildNow, Home, PhoneTimeToday, ScheduleNow, WaitingApp } from '@/api/endpoints/home';
import type { Meta } from '@/api/endpoints/meta';
import type { ReportRow } from '@/api/endpoints/report';
import type { YouTubeRequest } from '@/api/endpoints/youtube';
import { device } from '@/pages/devices/deviceFixtures';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { HomePage } from './HomePage';
import { notPaused, pausedBy } from './pauseFixtures';

const NOW = '2026-10-01T12:00:00Z';

const ava: ChildNow = {
  id: 1,
  name: 'Ava',
  pause: notPaused(),
  schedules: [],
  phones_screen_time_off: [],
  phone_id: null,
  today: null,
};

const bedtime: ScheduleNow = {
  id: 2,
  name: 'Bedtime',
  lockout_all: true,
  until: null,
  shifted: false,
  device: null,
};

const phoneTime: PhoneTimeToday = {
  date: '2026-10-01',
  minutes: null,
  used: 0,
  extra: 0,
  not_counting: [],
};

const tablet = { id: 9, name: "Ava's tablet" };

const game: WaitingApp = {
  device_id: 7,
  user_id: 1,
  person: 'Ava',
  package: 'com.example.game',
  label: 'A Game',
  preloaded: false,
  first_seen_at: NOW,
};

const siteRequest: ReportRow = {
  id: 31,
  ts: NOW,
  approval_requested_at: NOW,
  username: 'ava1',
  user_id: 1,
  person: 'Ava',
  device_id: 7,
  device_label: 'Laptop',
  device_mac: 'aa:bb:cc:dd:ee:07',
  ip_address: null,
  domain: 'games.example.com',
  path: null,
  series_id: null,
  series_name: null,
  item: null,
  allowed: false,
  reason: 'domain_not_assigned',
  blocked_by: null,
  approvable: true,
  asked_from_kids: false,
};

const videoRequest: YouTubeRequest = {
  id: 5,
  kind: 'video',
  target_id: 'abc',
  title: 'A video',
  channel_id: 'UC1',
  channel_title: 'A channel',
  thumbnail_url: null,
  status: 'pending',
  parent_note: null,
  created_at: NOW,
  decided_at: null,
  requester: { user_id: 1, device_id: null, name: 'Ava' },
  previous: null,
  live_state: null,
  live_starts_at: null,
  expired: false,
};

const newDevice = {
  id: 40,
  mac_address: 'aa:bb:cc:dd:ee:40',
  label: null,
  current_hostname: 'new-tablet',
  manufacturer: null,
  created_at: NOW,
} as PendingDevice;

const empty: Home = {
  children: [],
  apps: [],
  time_requests: [],
  site_requests: [],
  youtube_requests: [],
  folder_requests: {},
  new_devices: [],
  without_owner: [],
  household_paused_at: null,
};

/** What the page sent, as "METHOD path" with its body. */
let sent: [string, unknown][];

function show(home: Partial<Home>, more: Partial<Meta> = {}) {
  server.use(
    http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, ...more })),
    http.get('/api/v1/home', () => HttpResponse.json({ ...empty, ...home })),
    http.all('/api/v1/*', async ({ request }) => {
      if (request.method === 'GET') return undefined;
      const text = await request.text();
      sent.push([
        `${request.method} ${new URL(request.url).pathname.replace('/api/v1', '')}`,
        text ? (JSON.parse(text) as unknown) : null,
      ]);
      return HttpResponse.json({
        notice: { code: 'x', text: 'Done.', params: {}, level: 'success' },
      });
    }),
  );
  return renderWithRouter([
    { path: '/', element: <HomePage /> },
    { path: '*', element: <p>Another page</p> },
  ]);
}

const confirmWith = async (name: string) => {
  await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name }));
};

beforeEach(() => {
  sent = [];
});

describe('Home: the children', () => {
  it('says what is on for a child and until when, and what they used', async () => {
    show({
      children: [
        {
          ...ava,
          schedules: [
            { ...bedtime, id: 2, name: 'Homework', lockout_all: false },
            { ...bedtime, id: 3, name: 'Everyday', lockout_all: false },
          ],
          phone_id: 7,
          today: { ...phoneTime, minutes: 90, used: 75, extra: 30 },
        },
        { ...ava, id: 2, name: 'Ben' },
      ],
    });

    expect(await screen.findByText('Homework is on (also on: Everyday)')).toBeInTheDocument();
    expect(screen.getByText('Phone: 1 h 15 min of 2 h used today')).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '63');
    expect(screen.getByRole('link', { name: 'Ava' })).toHaveAttribute('href', '/users/1');
    expect(screen.getByText('No schedule on right now')).toBeInTheDocument();
  });

  it('says a lockout turns the internet off, with its end', async () => {
    const until = new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString();
    show({
      children: [
        {
          ...ava,
          schedules: [{ ...bedtime, until }],
        },
      ],
    });

    expect(await screen.findByText(/^Internet off: Bedtime until \w{3}.* [AP]M$/)).toBeVisible();
  });

  it('names the device a schedule is on for, when it is only that one', async () => {
    const until = new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString();
    const homework = { ...bedtime, id: 3, name: 'Homework', lockout_all: false };
    show({
      children: [
        { ...ava, schedules: [{ ...bedtime, until, device: tablet }] },
        {
          ...ava,
          id: 2,
          name: 'Ben',
          schedules: [homework, { ...bedtime, device: { id: 10, name: "Ben's laptop" } }],
        },
      ],
    });

    expect(
      await screen.findByText(/^On Ava's tablet: Bedtime until \w{3}.* [AP]M$/),
    ).toBeInTheDocument();
    expect(screen.getByText('Homework is on')).toBeInTheDocument();
    expect(screen.getByText("On Ben's laptop: Bedtime")).toBeInTheDocument();
    expect(screen.queryByText(/Internet off|No schedule/)).toBeNull();
  });

  it('says which phone bedtime is off on, next to the schedule', async () => {
    show({
      children: [
        {
          ...ava,
          schedules: [bedtime],
          phones_screen_time_off: [
            { device_id: 7, label: "Ava's phone", until: '2026-10-01T22:30:00Z' },
          ],
        },
      ],
    });

    expect(await screen.findByText('Internet off: Bedtime')).toBeInTheDocument();
    expect(
      await screen.findByText(
        "Bedtime and downtime are off on Ava's phone until 6:30 PM, turned off on the phone.",
      ),
    ).toBeInTheDocument();
  });

  it('pauses a child after asking, and resumes one without', async () => {
    show({ children: [ava, { ...ava, id: 2, name: 'Ben', pause: pausedBy('person') }] });

    await userEvent.click(await screen.findByRole('button', { name: 'Pause Ava' }));
    await confirmWith('Pause');
    await userEvent.click(await screen.findByRole('button', { name: 'Resume Ben' }));

    await waitFor(() => {
      expect(sent.map(([call]) => call)).toEqual(['POST /users/1/pause', 'POST /users/2/resume']);
    });
    expect(screen.getByText(/^Internet paused since /)).toBeInTheDocument();
  });

  it('a child with some devices paused says how many, and can be paused or resumed', async () => {
    show({ children: [{ ...ava, pause: notPaused(3, 1) }] });

    expect(await screen.findByText('1 of 3 devices is paused')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pause Ava' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resume Ava' })).toBeInTheDocument();
    expect(screen.queryByText('Paused')).toBeNull();
  });

  it('a child held by the pause of the whole house is paused, with no Resume of their own', async () => {
    show({ household_paused_at: NOW, children: [{ ...ava, pause: pausedBy('house') }] });

    expect(await screen.findByText('Paused')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Resume it on Devices' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Pause|Resume) Ava$/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Resume everyone' })).toBeInTheDocument();
  });

  it('gives more time today through a managed phone', async () => {
    show({
      children: [{ ...ava, phone_id: 7, today: { ...phoneTime, minutes: 60, used: 60 } }],
    });

    await userEvent.click(await screen.findByRole('button', { name: 'More time for Ava' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add 30 min' }));

    await waitFor(() => {
      expect(sent).toEqual([
        ['POST /devices/7/managed/extra-time', { package: null, minutes: 30 }],
      ]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it("says when a phone can't count its time, in place of a bar that would be wrong", async () => {
    show({
      children: [
        {
          ...ava,
          phone_id: 7,
          today: { ...phoneTime, minutes: 120, not_counting: [{ id: 7, name: "Ava's phone" }] },
        },
      ],
    });

    expect(
      await screen.findByText(
        "Usage access is off on Ava's phone, so it can't count time and acts as if any limit is used up.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/used today/)).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
  });

  it('offers no more time where no limit counts it', async () => {
    show({
      children: [
        ava,
        {
          ...ava,
          id: 2,
          name: 'Ben',
          phone_id: 8,
          today: { ...phoneTime, used: 5 },
        },
      ],
    });

    expect(await screen.findByText('Phone: 5 min used today, no limit')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /More time/ })).not.toBeInTheDocument();
  });
});

describe('Home: what waits for a parent', () => {
  it('shows only the parts with something in them', async () => {
    show({});

    expect(await screen.findByText('Filtering is working')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add a child' })).toHaveAttribute('href', '/users');
    expect(screen.queryByText(/^(Alerts|Requests|Apps to approve)/)).not.toBeInTheDocument();
  });

  it("counts a phone's new safety alerts and never says what they are", async () => {
    show({}, { safety_findings: [{ device_id: 7, label: "Ava's phone", user_id: 1, new: 3 }] });

    expect(await screen.findByText("3 new safety alerts on Ava's phone")).toBeInTheDocument();
    expect(screen.getByRole('link', { name: "Review the alerts on Ava's phone" })).toHaveAttribute(
      'href',
      '/alerts?child=1',
    );
  });

  it("shows new safety alerts and what is wrong with OptiGate when Home's own data can't load", async () => {
    const ALERTS = 'Safety alerts nobody opened yet';
    show(
      {},
      {
        safety_findings: [{ device_id: 7, label: "Ava's phone", user_id: 1, new: 3 }],
        interception_down: true,
      },
    );
    server.use(http.get('/api/v1/home', () => new HttpResponse(null, { status: 500 })));

    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: ALERTS })).toHaveTextContent(
      "3 new safety alerts on Ava's phone",
    );
    expect(screen.getByText("Filtering isn't working")).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause the whole house' })).toBeNull();

    server.use(http.get('/api/v1/home', () => HttpResponse.json({ ...empty, children: [ava] })));
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(
      await screen.findByRole('button', { name: 'Pause the whole house' }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole('list', { name: ALERTS })).toHaveLength(1);
    expect(screen.getAllByText("Filtering isn't working")).toHaveLength(1);
  });

  it("approves ticked apps of several children, each on a phone of the child's", async () => {
    show({
      apps: [
        game,
        { ...game, package: 'com.example.chat', label: 'Chat' },
        { ...game, user_id: 2, person: 'Ben', device_id: 8 },
      ],
    });

    await userEvent.click(await screen.findByRole('checkbox', { name: 'Chat' }));
    const ben = screen.getByRole('table', { name: 'Apps waiting for Ben' });
    await userEvent.click(within(ben).getByRole('checkbox', { name: 'A Game' }));
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }));

    await waitFor(() => {
      expect(sent).toEqual([
        [
          'POST /devices/7/managed/apps/decisions',
          { decisions: [{ package: 'com.example.chat', decision: 'approved' }] },
        ],
        [
          'POST /devices/8/managed/apps/decisions',
          { decisions: [{ package: 'com.example.game', decision: 'approved' }] },
        ],
      ]);
    });
  });

  it('asks before turning apps down', async () => {
    show({ apps: [game] });

    expect(await screen.findByRole('button', { name: "Don't approve" })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: 'A Game' }));
    await userEvent.click(screen.getByRole('button', { name: "Don't approve" }));
    expect(sent).toEqual([]);
    await confirmWith('Not approved');

    await waitFor(() => {
      expect(sent).toEqual([
        [
          'POST /devices/7/managed/apps/decisions',
          { decisions: [{ package: 'com.example.game', decision: 'not_approved' }] },
        ],
      ]);
    });
  });

  it('shortens a long list, and ticking all ticks only what shows', async () => {
    const apps = Array.from({ length: 9 }, (_, i) => ({
      ...game,
      package: `com.example.app${String(i)}`,
      label: `App ${String(i)}`,
    }));
    show({ apps });

    await userEvent.click(await screen.findByRole('checkbox', { name: 'Tick all: Ava (9 apps)' }));
    expect(screen.getByText('Ticked: App 0, App 1, App 2, App 3, App 4, App 5')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: "Show all 9 of Ava's apps" }));
    expect(screen.getByRole('checkbox', { name: 'App 8' })).not.toBeChecked();
  });

  it('answers a request for more time', async () => {
    const request = {
      id: 3,
      device_id: 7,
      user_id: 1,
      person: 'Ava',
      label: 'A Game',
      created_at: NOW,
    };
    show({
      time_requests: [request, { ...request, id: 4, person: 'Ben', label: null }],
    });

    expect(await screen.findByText('Ava asks for more time on A Game')).toBeInTheDocument();
    const game15 = within(screen.getByRole('group', { name: /A Game/ }));
    await userEvent.click(game15.getByRole('button', { name: '15 min' }));
    await userEvent.click(screen.getByRole('button', { name: 'No more time for Ben' }));

    await waitFor(() => {
      expect(sent).toEqual([
        ['POST /devices/7/managed/time-requests/3', { grant: true, minutes: 15 }],
        ['POST /devices/7/managed/time-requests/4', { grant: false }],
      ]);
    });
  });

  it('allows a site for the child who asked, or says no', async () => {
    show({
      children: [ava],
      site_requests: [
        siteRequest,
        { ...siteRequest, id: 32, user_id: null, person: null, domain: 'other.example.com' },
      ],
    });

    expect(await screen.findByText('Ava asks for games.example.com')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'No to other.example.com' }));
    expect(screen.getByText('Laptop asks for other.example.com')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Allow for Ava' }));

    await waitFor(() => {
      expect(sent).toEqual([
        ['POST /report/dismiss', { log_id: 32 }],
        ['POST /report/approve', { log_id: 31, scope: 'user' }],
      ]);
    });
  });

  it('allows a site for everyone, the only yes when nobody is known to have asked', async () => {
    const unknown = { user_id: null, person: null, device_id: null };
    show({
      site_requests: [
        { ...siteRequest, ...unknown, device_label: null, device_mac: null, asked_from_kids: true },
      ],
    });

    const request = within(
      (await screen.findByText('Someone asks for games.example.com')).closest('li') as HTMLElement,
    );
    expect(request.getByText(/Asked from the Kids Dashboard, not visited/)).toBeInTheDocument();
    expect(request.getAllByRole('button').map((button) => button.textContent)).toEqual([
      'Allow for everyone',
      'No',
    ]);
    await userEvent.click(
      request.getByRole('button', { name: 'Allow for everyone: games.example.com' }),
    );

    await waitFor(() => {
      expect(sent).toEqual([['POST /report/approve', { log_id: 31, scope: 'global' }]]);
    });
  });

  it('asks before a whole site is allowed for everyone', async () => {
    show({ site_requests: [siteRequest] });
    server.use(
      http.post('/api/v1/report/approve', async ({ request }) => {
        sent.push(['approve', await request.json()]);
        return HttpResponse.json({
          outcome: 'confirm_widen',
          host: 'games.example.com',
          parent: 'example.com',
          categories: ['Games'],
          label: 'everyone',
          label_kind: 'everyone',
        });
      }),
    );
    await userEvent.click(await screen.findByRole('button', { name: /^Allow for everyone/ }));
    await confirmWith('Allow all of example.com for everyone');

    await waitFor(() => {
      expect(sent).toEqual([
        ['approve', { log_id: 31, scope: 'global' }],
        ['approve', { log_id: 31, scope: 'global', widen_to: 'example.com' }],
      ]);
    });
  });

  it('sends one page of a site to its review, never to everyone', async () => {
    show({ site_requests: [{ ...siteRequest, path: '/one', reason: 'path_not_allowed' }] });

    expect(await screen.findByRole('button', { name: 'Review the page' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /for everyone/ })).not.toBeInTheDocument();
  });

  it('answers a video request, and sends the finer choices to its page', async () => {
    show({ youtube_requests: [videoRequest] });

    expect(await screen.findByText('Ava asks to watch A video')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /ways to answer A video/ })).toHaveAttribute(
      'href',
      '/integrations/youtube',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Allow A video' }));

    await waitFor(() => {
      expect(sent).toEqual([
        ['POST /integrations/youtube/requests/5/decision', { action: 'approve_video', note: '' }],
      ]);
    });
  });

  it("links to an integration folder's own requests", async () => {
    show({ folder_requests: { example: 2 } });

    expect(await screen.findByText('Requests (2)')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Review: example: 2' })).toHaveAttribute(
      'href',
      '/integrations/example',
    );
  });
});

describe('Home: devices and system', () => {
  it('names new devices, to set up or dismiss', async () => {
    show({ new_devices: [newDevice] });

    expect(await screen.findByRole('link', { name: 'Set up new-tablet' })).toHaveAttribute(
      'href',
      '/devices/40',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss new-tablet' }));

    await waitFor(() => {
      expect(sent.map(([call]) => call)).toEqual(['POST /devices/40/dismiss-pending']);
    });
  });

  it('names the devices without an owner, and which of them are paused', async () => {
    show({
      without_owner: [
        device(1, {
          label: "Ben's tablet",
          pause: { by: 'device', since: '2026-12-01T12:00:00Z' },
        }),
        device(2, { label: 'Laptop' }),
      ],
    });

    expect(await screen.findByText('2 devices have no owner')).toBeInTheDocument();
    expect(screen.getByText("Ben's tablet (paused), Laptop")).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Choose an owner' })).toHaveAttribute(
      'href',
      '/devices',
    );
  });

  it('says when filtering is not working', async () => {
    show({}, { interception_down: true });

    expect(await screen.findByText("Filtering isn't working")).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See details' })).toHaveAttribute(
      'href',
      '/system?tab=health',
    );
  });

  it('pauses the whole house after asking, and resumes it', async () => {
    const { unmount } = show({});
    await userEvent.click(await screen.findByRole('button', { name: 'Pause the whole house' }));
    await confirmWith('Pause the whole house');
    await waitFor(() => {
      expect(sent.map(([call]) => call)).toEqual(['POST /devices/pause-all']);
    });
    unmount();

    show({ household_paused_at: NOW });
    await userEvent.click(await screen.findByRole('button', { name: 'Resume everyone' }));
    await waitFor(() => {
      expect(sent.at(-1)?.[0]).toBe('POST /devices/resume-all');
    });
  });
});

describe('Home: search', () => {
  it("finds the household's things and the menu's pages, and opens one", async () => {
    const { router } = show({});
    server.use(
      http.get('/api/v1/search', ({ request }) => {
        const q = new URL(request.url).searchParams.get('q');
        return HttpResponse.json({
          items: q === 'sched' ? [{ kind: 'app', id: 7, label: 'Scheduler', detail: 'Phone' }] : [],
        });
      }),
    );
    await userEvent.type(await screen.findByRole('combobox'), 'sched');

    expect(await screen.findByRole('option', { name: /Scheduler/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('option', { name: 'Schedules' }));
    expect(await screen.findByText('Another page')).toBeInTheDocument();
    expect(router.state.location).toMatchObject({ pathname: '/rules', search: '?tab=schedules' });
  });

  it('says when nothing is found', async () => {
    show({});
    server.use(http.get('/api/v1/search', () => HttpResponse.json({ items: [] })));

    await userEvent.type(await screen.findByRole('combobox'), 'zzz');

    expect(await screen.findByText('Nothing found for “zzz”')).toBeInTheDocument();
  });
});
