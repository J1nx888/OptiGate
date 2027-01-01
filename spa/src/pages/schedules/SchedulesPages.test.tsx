import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { EntityLookups } from '@/api/endpoints/lookups';
import type { ScheduleDetail, ScheduleListRow, SchedulesResponse } from '@/api/endpoints/schedules';
import { zoneAbbreviation } from '@/datetime/format';
import { fold, unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { AddScheduleForm } from './AddScheduleForm';
import { ScheduleDetailPage } from './ScheduleDetailPage';
import { SchedulesTab } from './SchedulesTab';

const notice = (code: string, text: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' }, ...extra });

const summary = (
  id: number,
  name: string,
  over: Partial<ScheduleListRow> = {},
): ScheduleListRow => ({
  id,
  name,
  time_zone: 'America/New_York',
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 2,
  applies_to: { is_global: false, users: ['Alex'], groups: ['TVs'], devices: [] },
  windows: [{ days: ['mon', 'tue', 'wed', 'thu'], start_time: '15:00', end_time: '20:30' }],
  ...over,
});

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Alex', username: 'kid1' }],
  groups: [{ id: 2, label: 'TVs', ignored: false }],
  devices: [],
};

function serveList(over: Partial<SchedulesResponse> = {}) {
  const body: SchedulesResponse = {
    items: [
      summary(1, 'Free Time'),
      summary(2, 'Bedtime', {
        lockout_all: true,
        is_fallback: true,
        applies_to: { is_global: true, users: [], groups: [], devices: [] },
        time_zone: 'America/Denver',
        windows: [
          {
            days: ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'],
            start_time: '21:00',
            end_time: '06:30',
          },
          { days: ['sat'], start_time: '00:00', end_time: '00:00' },
        ],
      }),
    ],
    household_time_zone: 'America/New_York',
    coverage_gaps: [],
    active_overrides: [],
    ...over,
  };
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/schedules', () => HttpResponse.json(body)),
  );
}

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

const renderList = () =>
  renderWithRouter(
    [
      { path: '/schedules', element: <SchedulesTab /> },
      { path: '/schedules/:scheduleId', element: <p>detail page</p> },
    ],
    '/schedules',
  );

describe('SchedulesTab', () => {
  it('each row says when it is on, what it blocks and who it applies to', async () => {
    serveList();
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    const free = screen.getByRole('row', { name: /Free Time/ });
    expect(free).toHaveTextContent('Mon to Thu, 3:00 PM to 8:30 PM. Blocks 2 categories.');
    expect(free).toHaveTextContent('Alex, TVs');
    // The household's own time zone goes without saying.
    expect(free).not.toHaveTextContent('Times are in');
    const bed = screen.getByRole('row', { name: /Bedtime/ });
    expect(bed).toHaveTextContent(
      'Every day, 9:00 PM to 6:30 AM; Sat, all day. Times are in America/Denver. ' +
        'No internet. Used only when no other schedule is on.',
    );
    expect(bed).toHaveTextContent('Everyone');
    expect(within(bed).getByRole('link', { name: 'Open Bedtime' })).toHaveAttribute(
      'href',
      '/schedules/2',
    );
  });

  it('the add form sends structured windows with the household zone by default', async () => {
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/schedules', async ({ request }) => {
        sent.push(await request.json());
        return notice('schedules.add.done', 'Added.', { id: 9 });
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a schedule' }));
    const add = screen.getByRole('form', { name: 'Add a schedule' });
    await userEvent.type(within(add).getByRole('textbox', { name: 'Name' }), 'School');
    const first = within(add).getByRole('group', { name: 'Time window 1' });
    await userEvent.click(within(first).getByRole('checkbox', { name: 'Mon' }));
    await userEvent.click(within(add).getByRole('button', { name: '+ Add another time window' }));
    const second = within(add).getByRole('group', { name: 'Time window 2' });
    await userEvent.click(within(second).getByRole('checkbox', { name: 'Sat' }));
    await userEvent.type(within(second).getByLabelText('Starts'), '07:00');
    await userEvent.type(within(second).getByLabelText('Ends'), '21:30');
    await userEvent.click(within(add).getByRole('checkbox', { name: 'No internet at all' }));
    await userEvent.click(within(add).getByRole('button', { name: 'Add schedule' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          name: 'School',
          windows: [
            { days: ['mon'], start_time: '21:00', end_time: '06:00' },
            { days: ['sat'], start_time: '07:00', end_time: '21:30' },
          ],
          time_zone: 'America/New_York',
          lockout_all: true,
          is_fallback: false,
        },
      ]);
    });
  });

  it('the add form sends who the schedule is for when the page around it says', async () => {
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/schedules', async ({ request }) => {
        sent.push(await request.json());
        return notice('schedules.add.done', 'Added.', { id: 9 });
      }),
    );
    const forAlex = { is_global: false, user_ids: [5], group_ids: [], device_ids: [] };
    renderWithRouter(
      [
        {
          path: '/',
          element: (
            <AddScheduleForm
              householdZone="America/New_York"
              access={forAlex}
              onAdded={() => undefined}
            />
          ),
        },
      ],
      '/',
    );
    await userEvent.type(await screen.findByRole('textbox', { name: 'Name' }), 'School');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Mon' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add schedule' }));
    await waitFor(() => {
      expect(sent).toEqual([expect.objectContaining({ name: 'School', access: forAlex })]);
    });
  });

  it('a window error from the server shows under the windows', async () => {
    serveList();
    server.use(
      http.post('/api/v1/schedules', () =>
        HttpResponse.json(
          {
            error: {
              code: 'schedules.windows.no_day',
              text: 'Pick at least one day for every time window.',
              field: 'windows',
            },
          },
          { status: 400 },
        ),
      ),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a schedule' }));
    const add = screen.getByRole('form', { name: 'Add a schedule' });
    await userEvent.type(within(add).getByRole('textbox', { name: 'Name' }), 'School');
    await userEvent.click(within(add).getByRole('button', { name: 'Add schedule' }));
    expect(await within(add).findByRole('alert')).toHaveTextContent(
      'Pick at least one day for every time window.',
    );
  });

  it('the window editor keeps at least one row and at most twenty', async () => {
    serveList();
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a schedule' }));
    const add = screen.getByRole('form', { name: 'Add a schedule' });
    expect(within(add).getByRole('button', { name: 'Remove' })).toBeDisabled();
    const more = within(add).getByRole('button', { name: '+ Add another time window' });
    // fireEvent and a plain selector: 20 rows of MUI checkboxes make role
    // queries and userEvent slow under coverage.
    for (let i = 0; i < 19; i += 1) fireEvent.click(more);
    expect(add.querySelectorAll('[role="group"][aria-label^="Time window"]')).toHaveLength(20);
    expect(more).toBeDisabled();
  }, 20_000);

  it('shift mode needs a who, then sends the picked target', async () => {
    unfoldAll();
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/schedule-overrides', async ({ request }) => {
        sent.push(await request.json());
        return notice('overrides.add.done', 'Forced.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    const shift = fold('Use a different schedule for now');
    await userEvent.click(shift.getByRole('button', { name: 'Use it now' }));
    expect(await shift.findByRole('alert')).toHaveTextContent('Pick who this applies to.');
    expect(sent).toEqual([]);
    await userEvent.click(shift.getByRole('combobox', { name: 'Who' }));
    await userEvent.click(await screen.findByRole('option', { name: 'TVs (group)' }));
    await userEvent.click(shift.getByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 1, target: 'group:2', duration_minutes: 120 }]);
    });
  });

  it('gaps, and an override in force shown without unfolding anything, with cancel', async () => {
    serveList({
      coverage_gaps: [
        {
          kind: 'group',
          id: 2,
          label: 'TVs',
          gaps: [{ start: '2026-10-06T00:00:00Z', end: '2026-10-06T00:30:00Z' }],
        },
      ],
      active_overrides: [
        {
          id: 7,
          schedule_name: 'Free Time',
          target_label: 'Alex',
          target_kind: 'user',
          expires_at: '2026-10-01T20:00:00Z',
        },
      ],
    });
    const cancelled: string[] = [];
    server.use(
      http.delete('/api/v1/schedule-overrides/:id', ({ params }) => {
        cancelled.push(String(params.id));
        return notice('overrides.cancel.done', 'Cancelled.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    // Folded: how each part stands is on its header.
    expect(
      screen.getByRole('button', { name: /^Use a different schedule for now/ }),
    ).toHaveTextContent('1 in use now');
    const gaps = screen.getByRole('button', { name: /^Times no schedule covers/ });
    expect(gaps).toHaveTextContent('1 to look at');
    expect(gaps).toHaveAttribute('aria-expanded', 'false');
    const row = screen.getByRole('row', { name: /^Free Time Alex/ });
    expect(row).toHaveTextContent('Free Time');
    await userEvent.click(gaps);
    expect(fold('Times no schedule covers').getByText(/Mon 8:00 PM–8:30 PM/)).toHaveTextContent(
      `TVs (group): Mon 8:00 PM–8:30 PM ${zoneAbbreviation('America/New_York')}`,
    );
    await userEvent.click(within(row).getByRole('button', { name: 'Stop' }));
    await waitFor(() => {
      expect(cancelled).toEqual(['7']);
    });
  });
});

const NOT_ALWAYS = { everyone: false, names: [] };

function serveDetail(over: Partial<ScheduleDetail> = {}) {
  const body: ScheduleDetail = {
    schedule: summary(3, 'School'),
    access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] },
    category_ids: [11],
    all_categories: [
      { id: 11, name: 'Social', always: NOT_ALWAYS },
      { id: 12, name: 'Games', always: NOT_ALWAYS },
    ],
    coverage_gaps: [],
    phone_apps: { apps: [], known: [], mode: 'pause' },
    ...over,
  };
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/schedules/3', () => HttpResponse.json(body)),
  );
}

const renderDetail = () =>
  renderWithRouter(
    [
      { path: '/schedules/:scheduleId', element: <ScheduleDetailPage /> },
      { path: '/rules', element: <p>rules page</p> },
    ],
    '/schedules/3',
  );

describe('ScheduleDetailPage', () => {
  it('opened again after a change made elsewhere, it shows what is stored now', async () => {
    serveDetail();
    const { router } = renderDetail();
    expect(await screen.findByRole('checkbox', { name: 'Social' })).toBeChecked();

    await act(() => router.navigate('/rules'));
    const music = { package: 'com.example.music', label: 'Music' };
    serveDetail({
      schedule: summary(3, 'School days'),
      category_ids: [12],
      phone_apps: { apps: [music], known: [], mode: 'pause' },
    });
    await act(() => router.navigate('/schedules/3'));

    await screen.findByRole('heading', { name: 'School days', level: 1 });
    expect(screen.getByRole('textbox', { name: 'Schedule name' })).toHaveValue('School days');
    expect(screen.getByRole('checkbox', { name: 'Social' })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Games' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Music' })).toBeChecked();
  });

  it('saving the schedule keeps the phone apps ticked and not saved yet, and the other way round', async () => {
    const known = [{ package: 'com.example.music', label: 'Music' }];
    serveDetail({ phone_apps: { apps: [], known, mode: 'pause' } });
    server.use(
      http.put('/api/v1/schedules/3', () => {
        serveDetail({
          schedule: summary(3, 'School days'),
          phone_apps: { apps: [], known, mode: 'pause' },
        });
        return notice('schedules.update.done', 'Saved.');
      }),
      http.put('/api/v1/schedules/3/apps', () => {
        serveDetail({
          schedule: summary(3, 'School days'),
          phone_apps: { apps: known, known, mode: 'pause' },
        });
        return notice('screen_time.saved', 'Saved.');
      }),
    );
    renderDetail();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Music' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Schedule name' }), ' days');
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await screen.findByRole('heading', { name: 'School days', level: 1 });
    expect(screen.getByRole('checkbox', { name: 'Music' })).toBeChecked();

    await userEvent.click(screen.getByRole('checkbox', { name: 'Games' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save apps' }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Save apps' })).toBeDisabled();
    });
    expect(screen.getByRole('checkbox', { name: 'Games' })).toBeChecked();
  });

  it('copy goes to the new schedule', async () => {
    serveDetail();
    server.use(
      http.post('/api/v1/schedules/3/copy', () =>
        notice('schedules.copy.done', 'Copied.', { id: 42 }),
      ),
    );
    const { router } = renderDetail();
    await userEvent.click(await screen.findByRole('button', { name: 'Copy this schedule' }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/schedules/42');
    });
  });

  it('delete asks first, then goes back to the Schedules tab', async () => {
    serveDetail();
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/schedules/:id', ({ params }) => {
        removed.push(String(params.id));
        return notice('schedules.delete.done', 'Removed.');
      }),
    );
    const { router } = renderDetail();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete School? This cannot be undone.');
    expect(removed).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('?tab=schedules');
    });
    expect(removed).toEqual(['3']);
  });

  it('one save sends everything, with the picked categories', async () => {
    serveDetail();
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/schedules/3', async ({ request }) => {
        sent.push(await request.json());
        return notice('schedules.update.done', 'Saved.');
      }),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    await userEvent.click(screen.getByRole('checkbox', { name: 'Games' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          name: 'School',
          windows: [{ days: ['mon', 'tue', 'wed', 'thu'], start_time: '15:00', end_time: '20:30' }],
          time_zone: 'America/New_York',
          lockout_all: false,
          is_fallback: false,
          access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] },
          category_ids: [11, 12],
        },
      ]);
    });
  });

  it('ticking Full lockout hides the categories and sends null; unticking brings them back (D16-1)', async () => {
    serveDetail();
    const sent: { category_ids: unknown; lockout_all: boolean }[] = [];
    server.use(
      http.put('/api/v1/schedules/3', async ({ request }) => {
        sent.push((await request.json()) as { category_ids: unknown; lockout_all: boolean });
        return notice('schedules.update.done', 'Saved.');
      }),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    const lockout = screen.getByRole('checkbox', { name: 'No internet at all' });
    await userEvent.click(lockout);
    expect(screen.queryByRole('checkbox', { name: 'Social' })).toBeNull();
    expect(screen.getByText(/They are kept, and come back if you untick it/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => {
      expect(sent.at(-1)).toMatchObject({ lockout_all: true, category_ids: null });
    });
    await userEvent.click(lockout);
    expect(screen.getByRole('checkbox', { name: 'Social' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Games' })).not.toBeChecked();
  });

  it('a name conflict lands on the name field', async () => {
    serveDetail();
    server.use(
      http.put('/api/v1/schedules/3', () =>
        HttpResponse.json(
          {
            error: {
              code: 'schedules.name.taken',
              text: "Another schedule is already called 'Bedtime'.",
              params: { name: 'Bedtime' },
              field: 'name',
            },
          },
          { status: 409 },
        ),
      ),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    const name = screen.getByRole('textbox', { name: 'Schedule name' });
    await userEvent.clear(name);
    await userEvent.type(name, 'Bedtime');
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    expect(
      await screen.findByText("Another schedule is already called 'Bedtime'."),
    ).toBeInTheDocument();
  });

  it('a schedule for some people can tick any category, large ones too', async () => {
    serveDetail({
      category_ids: [11],
      all_categories: [
        { id: 11, name: 'Social', always: NOT_ALWAYS },
        { id: 12, name: 'Huge', always: NOT_ALWAYS },
      ],
    });
    const sent: { category_ids: unknown }[] = [];
    server.use(
      http.put('/api/v1/schedules/3', async ({ request }) => {
        sent.push((await request.json()) as { category_ids: unknown });
        return notice('schedules.update.done', 'Saved.');
      }),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    const categories = card('Categories blocked during this window');
    await userEvent.click(categories.getByRole('checkbox', { name: 'Huge' }));
    expect(categories.queryByRole('alert')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => {
      expect(sent).toMatchObject([{ category_ids: [11, 12] }]);
    });
  });

  it('categories blocked for everyone at all times are listed apart, ticked and greyed', async () => {
    const always = (id: number) => ({
      id,
      name: `Service ${String(id)}`,
      always: { everyone: true, names: [] },
    });
    serveDetail({
      category_ids: [11],
      all_categories: [
        { id: 11, name: 'Social', always: { everyone: false, names: ['Alex', 'TVs'] } },
        ...[21, 22, 23, 24, 25, 26, 27].map(always),
      ],
    });
    const sent: { category_ids: unknown }[] = [];
    server.use(
      http.put('/api/v1/schedules/3', async ({ request }) => {
        sent.push((await request.json()) as { category_ids: unknown });
        return notice('schedules.update.done', 'Saved.');
      }),
    );
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    const allTime = within(screen.getByRole('group', { name: 'Blocked all the time' }));
    const boxes = allTime.getAllByRole('checkbox');
    expect(boxes).toHaveLength(6);
    boxes.forEach((box) => {
      expect(box).toBeChecked();
      expect(box).toBeDisabled();
    });
    expect(allTime.getByRole('link', { name: 'Service 21' })).toHaveAttribute(
      'href',
      '/categories/21',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show all 7' }));
    expect(allTime.getAllByRole('checkbox')).toHaveLength(7);

    const pick = within(
      screen.getByRole('group', { name: 'Categories blocked during this window' }),
    );
    expect(pick.getAllByRole('checkbox')).toHaveLength(1);
    expect(pick.getByText('(always blocked for Alex, TVs)')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => {
      expect(sent).toMatchObject([{ category_ids: [11] }]);
    });
  });

  it('no categories yet links to the Categories tab', async () => {
    serveDetail({ all_categories: [], category_ids: [] });
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    expect(screen.getByRole('link', { name: 'Rules > Categories' })).toHaveAttribute(
      'href',
      '/rules?tab=categories',
    );
  });

  it('picks the apps the schedule pauses on managed phones, saved on their own', async () => {
    let body: unknown = null;
    server.use(
      http.put('/api/v1/schedules/3/apps', async ({ request }) => {
        body = await request.json();
        return notice('screen_time.schedule_saved', 'Saved.');
      }),
    );
    serveDetail({
      phone_apps: {
        apps: [],
        known: [
          { package: 'com.example.game', label: 'A Game' },
          { package: 'com.example.chat', label: 'Chat' },
        ],
        mode: 'pause',
      },
    });
    renderDetail();

    const apps = await screen.findByRole('group', { name: 'Apps paused on managed phones' });
    await userEvent.click(within(apps).getByRole('checkbox', { name: 'A Game' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save apps' }));

    await waitFor(() => {
      expect(body).toEqual({ packages: ['com.example.game'], mode: 'pause' });
    });
  });

  it('only these apps work can be saved with none ticked, leaving calls', async () => {
    let body: unknown;
    server.use(
      http.put('/api/v1/schedules/3/apps', async ({ request }) => {
        body = await request.json();
        return notice('screen_time.schedule_saved_only', 'Saved.');
      }),
    );
    serveDetail({
      phone_apps: {
        apps: [],
        known: [{ package: 'com.example.maths', label: 'Maths' }],
        mode: 'pause',
      },
    });
    renderDetail();

    await userEvent.click(await screen.findByRole('radio', { name: 'Only these apps work' }));

    expect(screen.getByText(/With none ticked, only calls work/)).toBeInTheDocument();
    expect(
      screen.getByRole('group', { name: 'Apps that work on managed phones' }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save apps' }));

    await waitFor(() => {
      expect(body).toEqual({ packages: [], mode: 'only' });
    });
  });

  it('two apps of one name show their package and phones beneath', async () => {
    serveDetail({
      phone_apps: {
        apps: [],
        known: [
          { package: 'com.google.calendar', label: 'Calendar', devices: ['Tablet', 'Phone'] },
          { package: 'com.samsung.calendar', label: 'Calendar', devices: ['Phone'] },
          { package: 'com.example.chat', label: 'Chat', devices: ['Phone'] },
        ],
        mode: 'pause',
      },
    });
    renderDetail();

    const apps = await screen.findByRole('group', { name: 'Apps paused on managed phones' });

    expect(within(apps).getByText('com.google.calendar · Tablet · Phone')).toBeInTheDocument();
    expect(within(apps).getByText('com.samsung.calendar · Phone')).toBeInTheDocument();
    expect(within(apps).queryByText(/com\.example\.chat/)).not.toBeInTheDocument();
  });

  it('a full lockout says it pauses every app instead', async () => {
    serveDetail({ schedule: summary(3, 'School', { lockout_all: true }) });
    renderDetail();

    expect(
      await screen.findByText(/A schedule with no internet at all pauses every app/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save apps' })).toBeNull();
  });

  it('a deleted schedule says so with a link back', async () => {
    server.use(
      http.get('/api/v1/schedules/3', () =>
        HttpResponse.json(
          { error: { code: 'schedules.not_found', text: 'That schedule no longer exists.' } },
          { status: 404 },
        ),
      ),
    );
    renderDetail();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('That schedule no longer exists.');
    expect(within(alert).getByRole('link', { name: 'All schedules' })).toBeInTheDocument();
  });
});
