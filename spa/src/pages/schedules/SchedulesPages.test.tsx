import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { EntityLookups } from '@/api/endpoints/lookups';
import type { ScheduleDetail, SchedulesResponse } from '@/api/endpoints/schedules';
import type { ScheduleSummary } from '@/api/endpoints/users';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { ScheduleDetailPage } from './ScheduleDetailPage';
import { SchedulesPage } from './SchedulesPage';

const notice = (code: string, text: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' }, ...extra });

const summary = (
  id: number,
  name: string,
  over: Partial<ScheduleSummary> = {},
): ScheduleSummary => ({
  id,
  name,
  time_zone: 'America/New_York',
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 2,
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
      summary(2, 'Bedtime', { lockout_all: true, is_fallback: true, is_global: true }),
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
      { path: '/schedules', element: <SchedulesPage /> },
      { path: '/schedules/:scheduleId', element: <p>detail page</p> },
    ],
    '/schedules',
  );

describe('SchedulesPage', () => {
  it('rows show windows, zone, effect chips and who they apply to', async () => {
    serveList();
    renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    const free = screen.getByRole('row', { name: /Free Time/ });
    expect(free).toHaveTextContent('Mon–Thu 3:00 PM–8:30 PM');
    expect(free).toHaveTextContent('America/New_York');
    expect(free).toHaveTextContent('2 categories');
    expect(free).toHaveTextContent('Per-user/group/device');
    const bed = screen.getByRole('row', { name: /Bedtime/ });
    expect(within(bed).getByText('full lockout')).toBeInTheDocument();
    expect(within(bed).getByText('fallback')).toBeInTheDocument();
    expect(bed).toHaveTextContent('Everyone');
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
    const add = screen.getByRole('form', { name: 'Add a schedule' });
    await userEvent.type(within(add).getByRole('textbox', { name: 'Name' }), 'School');
    const first = within(add).getByRole('group', { name: 'Time window 1' });
    await userEvent.click(within(first).getByRole('checkbox', { name: 'Mon' }));
    await userEvent.click(within(add).getByRole('button', { name: '+ Add another time window' }));
    const second = within(add).getByRole('group', { name: 'Time window 2' });
    await userEvent.click(within(second).getByRole('checkbox', { name: 'Sat' }));
    await userEvent.type(within(second).getByLabelText('Starts'), '07:00');
    await userEvent.type(within(second).getByLabelText('Ends'), '21:30');
    await userEvent.click(
      within(add).getByRole('checkbox', { name: 'Full lockout (no internet at all)' }),
    );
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
    const add = screen.getByRole('form', { name: 'Add a schedule' });
    expect(within(add).getByRole('button', { name: 'Remove' })).toBeDisabled();
    const more = within(add).getByRole('button', { name: '+ Add another time window' });
    // fireEvent and a plain selector: 20 rows of MUI checkboxes make role
    // queries and userEvent slow under coverage.
    for (let i = 0; i < 19; i += 1) fireEvent.click(more);
    expect(add.querySelectorAll('[role="group"][aria-label^="Time window"]')).toHaveLength(20);
    expect(more).toBeDisabled();
  }, 20_000);

  it('copy goes to the new schedule page', async () => {
    serveList();
    server.use(
      http.post('/api/v1/schedules/1/copy', () =>
        notice('schedules.copy.done', 'Copied.', { id: 42 }),
      ),
    );
    const { router } = renderList();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    await userEvent.click(
      within(screen.getByRole('row', { name: /Free Time/ })).getByRole('button', { name: 'Copy' }),
    );
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/schedules/42');
    });
  });

  it('shift mode needs a who, then sends the picked target', async () => {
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
    const shift = card('Shift mode now');
    await userEvent.click(shift.getByRole('button', { name: 'Shift now' }));
    expect(await shift.findByRole('alert')).toHaveTextContent('Pick who this applies to.');
    expect(sent).toEqual([]);
    await userEvent.click(shift.getByRole('combobox', { name: 'Who' }));
    await userEvent.click(await screen.findByRole('option', { name: 'TVs (group)' }));
    await userEvent.click(shift.getByRole('button', { name: 'Shift now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 1, target: 'group:2', duration_minutes: 120 }]);
    });
  });

  it('gaps and active overrides, with cancel', async () => {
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
    expect(card('Gaps in schedule coverage').getByText(/Mon 8:00 PM–8:30 PM/)).toHaveTextContent(
      'TVs (group): Mon 8:00 PM–8:30 PM EDT',
    );
    const row = screen.getByRole('row', { name: /Alex/ });
    expect(row).toHaveTextContent('Free Time');
    await userEvent.click(within(row).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(cancelled).toEqual(['7']);
    });
  });
});

function serveDetail(over: Partial<ScheduleDetail> = {}) {
  const body: ScheduleDetail = {
    schedule: summary(3, 'School'),
    access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] },
    category_ids: [11],
    all_categories: [
      { id: 11, name: 'Social', over_threshold: false },
      { id: 12, name: 'Games', over_threshold: false },
    ],
    max_scoped: 5000,
    coverage_gaps: [],
    ...over,
  };
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/schedules/3', () => HttpResponse.json(body)),
  );
}

const renderDetail = () =>
  renderWithRouter(
    [{ path: '/schedules/:scheduleId', element: <ScheduleDetailPage /> }],
    '/schedules/3',
  );

describe('ScheduleDetailPage', () => {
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
    const lockout = screen.getByRole('checkbox', { name: 'Full lockout (no internet at all)' });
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

  it('a category too large for anyone but Everyone is flagged, and only Everyone may tick it (internal #256)', async () => {
    serveDetail({
      category_ids: [11, 13],
      all_categories: [
        { id: 11, name: 'Social', over_threshold: false },
        { id: 12, name: 'Huge', over_threshold: true },
        { id: 13, name: 'Ads', over_threshold: true },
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
    expect(categories.getByRole('checkbox', { name: 'Huge' })).toBeDisabled();
    expect(categories.getByText('too large: Everyone only').closest('[title]')).toHaveAttribute(
      'title',
      'Over 5000 domains, this category can only be blocked by a schedule set for Everyone.',
    );
    expect(categories.getByRole('checkbox', { name: 'Ads' })).toBeEnabled();
    expect(categories.getByText('not enforced')).toBeInTheDocument();
    expect(categories.getByRole('alert')).toHaveTextContent(
      "Too large to block on a schedule that isn't for Everyone, so they would not be blocked: Ads.",
    );
    await userEvent.click(categories.getByRole('checkbox', { name: 'Ads' }));
    expect(categories.queryByRole('alert')).toBeNull();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Block for Everyone' }));
    expect(categories.queryByText('too large: Everyone only')).toBeNull();
    await userEvent.click(categories.getByRole('checkbox', { name: 'Huge' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    await waitFor(() => {
      expect(sent).toMatchObject([{ category_ids: [11, 12] }]);
    });
  });

  it('during a full lockout, a kept category too large for this schedule links to its page', async () => {
    serveDetail({
      schedule: summary(3, 'School', { lockout_all: true }),
      category_ids: [11, 12],
      all_categories: [
        { id: 11, name: 'Social', over_threshold: false },
        { id: 12, name: 'Huge', over_threshold: true },
      ],
    });
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    const alert = card('Categories blocked during this window').getByRole('alert');
    expect(alert).toHaveTextContent(/can't be saved until they are taken off it/);
    expect(within(alert).getByRole('link', { name: 'Huge' })).toHaveAttribute(
      'href',
      '/categories/12',
    );
    expect(within(alert).queryByRole('link', { name: 'Social' })).toBeNull();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Block for Everyone' }));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('no categories yet links to the Categories page', async () => {
    serveDetail({ all_categories: [], category_ids: [] });
    renderDetail();
    await screen.findByRole('heading', { name: 'School', level: 1 });
    expect(screen.getByRole('link', { name: 'Categories' })).toHaveAttribute('href', '/categories');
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
