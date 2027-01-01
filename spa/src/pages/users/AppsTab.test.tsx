import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { ManagedAppItem, ManagedPhone } from '@/api/endpoints/awayFromHome';
import type { ChildDevice } from '@/api/endpoints/users';
import { managedPhone } from '@/pages/devices/phoneFixtures';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { childDevice, detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

const DAYS = [60, 60, 60, 60, 60, 120, 120];
const NO_DAYS = DAYS.map(() => null);
const DAYS_SENT = DAYS.map((minutes) => ({ minutes }));

const app = (label: string, over: Partial<ManagedAppItem> = {}): ManagedAppItem => ({
  package: `com.example.${label.toLowerCase()}`,
  label,
  preloaded: false,
  pausable: true,
  decision: 'approved',
  review: false,
  first_seen_at: '2026-11-09T12:00:00Z',
  on_phone: true,
  ...over,
});

const limit = (label: string, minutes: number, extra = 0) => ({
  package: `com.example.${label.toLowerCase()}`,
  label,
  minutes,
  used: 0,
  extra,
});

/** A phone with these apps; `used` is today's minutes by name. */
function phoneWith(
  apps: ManagedAppItem[],
  used: Record<string, number> = {},
  { on = true, limits = {}, bedtime = [] as string[] } = {},
): ManagedPhone {
  const known = apps
    .filter((each) => each.on_phone)
    .map(({ package: pkg, label }) => ({ package: pkg, label, used: used[label] ?? 0 }));
  return managedPhone({
    apps: { person: { id: 1, name: 'Alex' }, on, apps },
    bedtime: { apps: known.filter(({ label }) => bedtime.includes(label)), known },
    limits: {
      days: NO_DAYS,
      apps: [],
      known,
      today: { date: '2026-11-09', minutes: null, used: 0, extra: 0 },
      requests: [],
      answers: [],
      usage_access: true,
      ...limits,
    },
  });
}

function show(phones: Record<number, ManagedPhone>, devices?: ChildDevice[]) {
  serveChild(
    detail({
      devices:
        devices ??
        Object.keys(phones).map((id) =>
          childDevice({ id: Number(id), label: `Phone ${id}`, has_app: true }),
        ),
    }),
  );
  server.use(
    http.get('/api/v1/devices/:id', ({ params }) =>
      HttpResponse.json({ away: { managed: phones[Number(params.id)] } }),
    ),
  );
  return renderPage(<UserDetailPage />, { path: '/users/1?tab=apps', pattern: '/users/:userId' });
}

/** What the box is sent, in order. */
function sent() {
  const calls: { path: string; body: unknown }[] = [];
  const keep = async ({ request }: { request: Request }) => {
    calls.push({
      path: new URL(request.url).pathname.replace('/api/v1/devices/', ''),
      body: await request.json(),
    });
    return notice('limits.saved', 'Saved.');
  };
  server.use(
    http.put('/api/v1/devices/:id/managed/*', keep),
    http.patch('/api/v1/devices/:id/managed/*', keep),
    http.post('/api/v1/devices/:id/managed/*', keep),
  );
  return calls;
}

const rows = async () =>
  within(await screen.findByRole('list', { name: "Alex's apps" })).getAllByRole('listitem');

const rowOf = async (label: string) => {
  const row = (await rows()).find((each) => within(each).queryByText(label));
  if (!row) throw new Error(`no row for ${label}`);
  return row;
};

const pick = async (label: string, option: string) => {
  await userEvent.click(within(await rowOf(label)).getByRole('combobox', { name: label }));
  await userEvent.click(await screen.findByRole('option', { name: option }));
};

const options = async (label: string) => {
  await userEvent.click(within(await rowOf(label)).getByRole('combobox', { name: label }));
  return (await screen.findAllByRole('option')).map((option) => option.textContent);
};

describe('Apps on a child page', () => {
  it('lists waiting apps first, then the most used, each with its use and its rule', async () => {
    show({
      7: phoneWith(
        [
          app('Atlas'),
          app('Chess'),
          app('Video'),
          app('Gone', { on_phone: false, decision: 'not_approved' }),
          app('Settings', { pausable: false, decision: null }),
          app('Zoo', { decision: null, preloaded: true }),
        ],
        { Video: 25 },
        { limits: { apps: [limit('Video', 60, 15), limit('Atlas', 45)] } },
      ),
    });

    expect((await rows()).map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^ZooCame with the phone, No time countedWaiting for you/),
      expect.stringMatching(/^Video25 min today, \+15 min extra1 hour a day/),
      expect.stringMatching(/^AtlasNo time counted45 min a day/),
      expect.stringMatching(/^ChessNo time countedAllowed/),
      expect.stringMatching(/^SettingsIts time isn't countedAlways allowed/),
      expect.stringMatching(/^GoneNot on this phoneNot allowed/),
    ]);
    expect(screen.getByRole('heading', { name: "Apps on Alex's phone" })).toBeInTheDocument();
    expect(within(await rowOf('Settings')).queryByRole('combobox')).toBeNull();
  });

  it('limits a waiting app before it approves it', async () => {
    const calls = sent();
    show({
      7: phoneWith(
        [app('Zoo', { decision: null }), app('Video')],
        {},
        {
          limits: { days: DAYS, apps: [limit('Video', 60)] },
        },
      ),
    });

    await pick('Zoo', 'Minutes a day…');
    const form = await screen.findByRole('form', { name: 'Minutes a day for Zoo' });
    const save = within(form).getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();
    const field = within(form).getByRole('textbox', { name: 'Minutes a day' });
    await userEvent.type(field, '1441');
    expect(save).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.type(field, '30');
    await userEvent.click(save);

    await waitFor(() => {
      expect(calls).toEqual([
        {
          path: '7/managed/limits',
          body: { apps: [{ package: 'com.example.zoo', minutes: 30 }] },
        },
        {
          path: '7/managed/apps/decisions',
          body: { decisions: [{ package: 'com.example.zoo', decision: 'approved' }] },
        },
      ]);
    });
  });

  it('does not approve an app whose limit was refused', async () => {
    const calls = sent();
    server.use(
      http.patch('/api/v1/devices/7/managed/limits', () =>
        HttpResponse.json(
          { error: { code: 'test.refused', text: 'Too many.', params: {} } },
          { status: 400 },
        ),
      ),
    );
    show({ 7: phoneWith([app('Zoo', { decision: null })]) });

    await pick('Zoo', 'Minutes a day…');
    await userEvent.type(await screen.findByRole('textbox', { name: 'Minutes a day' }), '30');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('Too many.')).toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it('allows a limited app by taking its limit away', async () => {
    const calls = sent();
    show({ 7: phoneWith([app('Video')], {}, { limits: { apps: [limit('Video', 60)] } }) });

    await pick('Video', 'Allowed');

    await waitFor(() => {
      expect(calls).toEqual([
        {
          path: '7/managed/limits',
          body: { apps: [{ package: 'com.example.video', minutes: null }] },
        },
      ]);
    });
  });

  it('asks before an app is not allowed, in the words the phone page uses', async () => {
    const calls = sent();
    show({ 7: phoneWith([app('Chess')]) });

    await pick('Chess', 'Not allowed');
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent("It is uninstalled from every one of Alex's managed phones");
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(calls).toEqual([]);

    await pick('Chess', 'Not allowed');
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Not approved' }),
    );
    await waitFor(() => {
      expect(calls).toEqual([
        {
          path: '7/managed/apps/decisions',
          body: { decisions: [{ package: 'com.example.chess', decision: 'not_approved' }] },
        },
      ]);
    });
  });

  it('says why nothing can be set to Not allowed while install approvals are off', async () => {
    show({
      7: phoneWith([app('Chess'), app('Video', { decision: 'not_approved' })], {}, { on: false }),
    });

    expect(await options('Chess')).toEqual(['Allowed', 'Minutes a day…']);
    await userEvent.keyboard('{Escape}');
    expect(screen.getByText(/an app can't be set to Not allowed/)).toBeInTheDocument();
    expect(await rowOf('Video')).toHaveTextContent(
      'Not allowed again once install approvals are on',
    );
  });

  it('minutes changed elsewhere meanwhile show in the open form', async () => {
    const chess = (minutes: number) =>
      phoneWith([app('Chess')], {}, { limits: { apps: [limit('Chess', minutes)] } });
    const { queryClient } = show({ 7: chess(30) });
    await pick('Chess', 'Other minutes a day…');
    expect(screen.getByDisplayValue('30')).toBeInTheDocument();
    server.use(
      http.get('/api/v1/devices/:id', () => HttpResponse.json({ away: { managed: chess(50) } })),
    );
    await act(() => queryClient.invalidateQueries());
    expect(await screen.findByDisplayValue('50')).toBeInTheDocument();
  });

  it('offers no minutes for an app this phone does not have', async () => {
    show({ 7: phoneWith([app('Gone', { on_phone: false })]) });

    expect(await options('Gone')).toEqual(['Allowed', 'Not allowed']);
  });

  it('tells two apps of one name apart by their package, whatever the case', async () => {
    show({
      7: phoneWith([app('Calendar'), app('calendar', { package: 'org.example.calendar' })]),
    });

    await rows();
    [
      ['Calendar', 'com.example.calendar'],
      ['calendar', 'org.example.calendar'],
    ].forEach(([label = '', pkg = '']) => {
      expect(screen.getByRole('combobox', { name: `${label} (${pkg})` })).toBeInTheDocument();
      expect(screen.getByText(new RegExp(`^${pkg}`))).toBeInTheDocument();
    });
  });

  it('claims no use while the phone cannot count it', async () => {
    show({ 7: phoneWith([app('Chess')], {}, { limits: { usage_access: false } }) });

    expect(await rowOf('Chess')).not.toHaveTextContent('today');
    expect(screen.getByRole('alert')).toHaveTextContent('Usage access is off on Phone 7');
  });

  it('shows a long list in part, and all of it when asked', async () => {
    show({
      7: phoneWith(Array.from({ length: 20 }, (_each, i) => app(`App${String(i)}`))),
    });

    expect(await rows()).toHaveLength(12);
    await userEvent.click(screen.getByRole('button', { name: 'Show all 20 apps' }));
    expect(await rows()).toHaveLength(20);
  });

  it('picks which phone when there are several, and says so without one', async () => {
    show({ 7: phoneWith([app('Chess')]), 8: phoneWith([app('Video')]) });

    await rowOf('Chess');
    expect(screen.getByRole('heading', { name: "Apps on Alex's phones" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('combobox', { name: 'Phone' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Phone 8' }));
    expect(await rowOf('Video')).toBeInTheDocument();
  });

  it('says a child has no phone with the app', async () => {
    show({}, [childDevice()]);

    expect(await screen.findByText(/no phone with the OptiGate app, so there/)).toBeInTheDocument();
  });
});

describe('The whole phone on a child page', () => {
  const open = async (what: string) => {
    await userEvent.click(await screen.findByRole('button', { name: `Change: ${what}` }));
  };

  it('says the time for the week, and saves it without touching the apps', async () => {
    const calls = sent();
    show({
      7: phoneWith([app('Video')], {}, { limits: { days: DAYS, apps: [limit('Video', 60)] } }),
    });

    expect(await screen.findByText('Mon to Fri: 1 h; Sat, Sun: 2 h')).toBeInTheDocument();
    await open('Phone time');
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();
    await userEvent.clear(screen.getByRole('textbox', { name: 'Sunday' }));
    await userEvent.click(save);

    await waitFor(() => {
      expect(calls).toEqual([
        {
          path: '7/managed/limits',
          body: { days: [...DAYS_SENT.slice(0, -1), { minutes: null }] },
        },
      ]);
    });
  });

  it('has the bedtime apps and the install approvals switch', async () => {
    const calls = sent();
    show({ 7: phoneWith([app('Chess'), app('Video')], {}, { bedtime: ['Chess'] }) });

    expect(await screen.findByText('No limit')).toBeInTheDocument();
    await open('Bedtime apps');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Video' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save apps' }));
    await open('Install approvals');
    await userEvent.click(screen.getByRole('button', { name: 'Turn off install approvals' }));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {
        name: 'Turn off install approvals',
      }),
    );

    await waitFor(() => {
      expect(calls).toEqual([
        {
          path: '7/managed/bedtime-apps',
          body: { packages: ['com.example.chess', 'com.example.video'] },
        },
        { path: '7/managed/apps/approvals', body: { on: false } },
      ]);
    });
  });
});
