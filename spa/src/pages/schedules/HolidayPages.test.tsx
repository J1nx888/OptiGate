import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type {
  Holiday,
  HolidayDetail,
  HolidayPreview,
  HolidaysResponse,
} from '@/api/endpoints/holidays';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { HolidayDetailPage } from './HolidayDetailPage';
import { HolidaysCard } from './HolidaysCard';

const TODAY = '2026-10-13';
const EVERYONE = { is_global: true, user_ids: [], group_ids: [], device_ids: [] };

const notice = (code: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' }, ...extra });

const holiday = (id: number, name: string, over: Partial<Holiday> = {}): Holiday => ({
  id,
  name,
  day_type: 'sat',
  access: EVERYONE,
  dates: [],
  active_today: false,
  ...over,
});

const SNOW_DAY = holiday(1, 'Snow Day', {
  day_type: 'sun',
  active_today: true,
  dates: [
    { id: 11, start: '2026-01-27', end: '2026-01-27', yearly: false, status: 'past' },
    { id: 12, start: TODAY, end: TODAY, yearly: false, status: 'current' },
  ],
});

const lookups: EntityLookups = {
  users: [
    { id: 5, label: 'Alex', username: 'kid1' },
    { id: 6, label: 'Sam', username: 'kid2' },
  ],
  groups: [],
  devices: [],
};

function serveList(items: Holiday[]) {
  const body: HolidaysResponse = { items, today: TODAY, max_days: 366 };
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/holidays', () => HttpResponse.json(body)),
  );
}

function serveDetail(h: Holiday = SNOW_DAY) {
  const body: HolidayDetail = { holiday: h, today: TODAY, max_days: 366 };
  server.use(http.get(`/api/v1/holidays/${String(h.id)}`, () => HttpResponse.json(body)));
}

function servePreview() {
  server.use(
    http.get('/api/v1/holidays/1/preview', ({ request }) => {
      const date = new URL(request.url).searchParams.get('date') ?? '';
      const covered = date === TODAY;
      const body: HolidayPreview = {
        date,
        covered,
        day: covered ? 'sun' : 'wed',
        schedules: covered
          ? [{ id: 4, name: 'Bedtime', windows: [{ start_time: '21:00', end_time: '07:00' }] }]
          : [],
      };
      return HttpResponse.json(body);
    }),
  );
}

const renderCard = () =>
  renderWithRouter(
    [
      { path: '/schedules', element: <HolidaysCard /> },
      { path: '/schedules/holidays/:holidayId', element: <p>holiday page</p> },
    ],
    '/schedules',
  );

const renderDetail = () =>
  renderWithRouter(
    [
      { path: '/rules', element: <p>rules page</p> },
      { path: '/schedules/holidays/:holidayId', element: <HolidayDetailPage /> },
    ],
    '/schedules/holidays/1',
  );

describe('HolidaysCard (internal #276)', () => {
  beforeEach(unfoldAll);

  it('lists each holiday with what it behaves like, who it is for and its dates', async () => {
    serveList([
      holiday(2, 'Christmas', {
        dates: [
          { id: 21, start: '2026-12-21', end: '2027-01-01', yearly: false, status: 'upcoming' },
        ],
      }),
      SNOW_DAY,
      holiday(3, 'Spring break', { access: { ...EVERYONE, is_global: false, user_ids: [5, 6] } }),
    ]);
    renderCard();
    const holidays = await screen.findByRole('button', { name: /^Holidays/ });
    // What is on now comes before what is next.
    await waitFor(() => {
      expect(holidays).toHaveTextContent('On today: Snow Day');
    });
    const christmas = screen.getByRole('row', { name: /Christmas/ });
    expect(christmas).toHaveTextContent('like Saturday');
    expect(christmas).toHaveTextContent('Everyone');
    expect(christmas).toHaveTextContent('Next: Dec 21, 2026 to Jan 1, 2027');
    expect(christmas).toHaveTextContent('Upcoming');
    const snow = screen.getByRole('row', { name: /Snow Day/ });
    expect(snow).toHaveTextContent('like Sunday');
    expect(snow).toHaveTextContent('Today');
    expect(snow).toHaveTextContent('On today');
    const spring = screen.getByRole('row', { name: /Spring break/ });
    await waitFor(() => {
      expect(spring).toHaveTextContent('Alex, Sam');
    });
    expect(spring).toHaveTextContent('No dates yet');
    expect(within(spring).getByRole('link', { name: 'Add dates' })).toHaveAttribute(
      'href',
      '/schedules/holidays/3',
    );
  });

  it('a yearly holiday shows its next start without a year', async () => {
    serveList([
      holiday(4, 'Christmas Eve', {
        dates: [
          { id: 41, start: '2025-12-24', end: '2025-12-26', yearly: true, status: 'upcoming' },
        ],
      }),
    ]);
    renderCard();
    const row = await screen.findByRole('row', { name: /Christmas Eve/ });
    expect(row).toHaveTextContent('Next: Dec 24 to Dec 26, every year');
    expect(screen.getByRole('button', { name: /^Holidays/ })).toHaveTextContent(
      'Next: Christmas Eve, Dec 24 to Dec 26, every year',
    );
  });

  it('adds a holiday for Everyone and opens its page', async () => {
    serveList([]);
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/holidays', async ({ request }) => {
        sent.push(await request.json());
        return notice('holidays.add.done', { id: 7 });
      }),
    );
    renderCard();
    await userEvent.click(await screen.findByRole('button', { name: 'Add holiday' }));
    const form = screen.getByRole('form', { name: 'Add a holiday' });
    await userEvent.type(within(form).getByRole('textbox', { name: 'Name' }), 'Snow Day');
    await userEvent.click(within(form).getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('holiday page')).toBeInTheDocument();
    expect(sent).toEqual([{ name: 'Snow Day', day_type: 'sun', access: EVERYONE }]);
  });
});

describe('HolidayDetailPage (internal #276)', () => {
  it('lists its dates: a one-off can be copied to next year, every one removed', async () => {
    serveDetail(
      holiday(1, 'Snow Day', {
        dates: [
          ...SNOW_DAY.dates,
          { id: 13, start: '2025-12-24', end: '2025-12-26', yearly: true, status: 'upcoming' },
        ],
      }),
    );
    servePreview();
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/holidays/1/dates/11/next-year', () => {
        calls.push('copy 11');
        return notice('holidays.dates.add.done', { id: 14 });
      }),
      http.delete('/api/v1/holidays/1/dates/13', () => {
        calls.push('remove 13');
        return notice('holidays.dates.delete.done');
      }),
    );
    renderDetail();
    expect(await screen.findByRole('heading', { name: 'Snow Day', level: 1 })).toBeInTheDocument();
    const past = screen.getByRole('row', { name: /Jan 27, 2026/ });
    expect(past).toHaveTextContent('Past');
    const yearly = screen.getByRole('row', { name: /Dec 24 to Dec 26, every year/ });
    expect(within(yearly).queryByRole('button', { name: 'Copy to next year' })).toBeNull();
    await userEvent.click(within(past).getByRole('button', { name: 'Copy to next year' }));
    await userEvent.click(within(yearly).getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Remove Dec 24 to Dec 26, every year?');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(calls).toEqual(['copy 11', 'remove 13']);
    });
  });

  it('"Today only" and "Start now, until" start dates from today', async () => {
    serveDetail();
    servePreview();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/holidays/1/today', async ({ request }) => {
        sent.push(await request.json());
        return notice('holidays.dates.add.done', { id: 15 });
      }),
    );
    renderDetail();
    await userEvent.click(await screen.findByRole('button', { name: 'Today only' }));
    await userEvent.click(screen.getByRole('button', { name: 'Start now, until…' }));
    fireEvent.change(screen.getByLabelText('Until'), { target: { value: '2026-10-16' } });
    await userEvent.click(screen.getByRole('button', { name: 'Start' }));
    await waitFor(() => {
      expect(sent).toEqual([{}, { until: '2026-10-16' }]);
    });
  });

  it('adds dates, once or every year', async () => {
    serveDetail();
    servePreview();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/holidays/1/dates', async ({ request }) => {
        sent.push(await request.json());
        return notice('holidays.dates.add.done', { id: 16 });
      }),
    );
    renderDetail();
    const form = await screen.findByRole('form', { name: 'Add dates' });
    fireEvent.change(within(form).getByLabelText('From'), { target: { value: '2026-12-21' } });
    fireEvent.change(within(form).getByLabelText('To'), { target: { value: '2027-01-01' } });
    await userEvent.click(within(form).getByRole('checkbox', { name: 'Every year' }));
    await userEvent.click(within(form).getByRole('button', { name: 'Add dates' }));
    await waitFor(() => {
      expect(sent).toEqual([{ start: '2026-12-21', end: '2027-01-01', yearly: true }]);
    });
  });

  it('opened again after a change made elsewhere, it shows what is stored now', async () => {
    serveDetail();
    servePreview();
    const { router } = renderDetail();
    await screen.findByRole('form', { name: 'Holiday' });

    await act(() => router.navigate('/rules'));
    serveDetail({ ...SNOW_DAY, name: 'Storm day', access: { ...EVERYONE, is_global: false } });
    await act(() => router.navigate('/schedules/holidays/1'));

    await screen.findByRole('heading', { name: 'Storm day', level: 1 });
    const form = within(screen.getByRole('form', { name: 'Holiday' }));
    expect(form.getByRole('textbox', { name: 'Name' })).toHaveValue('Storm day');
    expect(form.getByRole('checkbox', { name: 'Everyone' })).not.toBeChecked();
  });

  it('saves its name, day type and who it is for in one go', async () => {
    serveDetail();
    servePreview();
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/holidays/1', async ({ request }) => {
        sent.push(await request.json());
        return notice('holidays.update.done');
      }),
    );
    renderDetail();
    const form = await screen.findByRole('form', { name: 'Holiday' });
    const name = within(form).getByRole('textbox', { name: 'Name' });
    await userEvent.clear(name);
    await userEvent.type(name, 'Snow day');
    await userEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ name: 'Snow day', day_type: 'sun', access: EVERYONE }]);
    });
  });

  it('previews a date: one of its own uses its day type, any other its weekday', async () => {
    serveDetail();
    servePreview();
    renderDetail();
    const status = await screen.findByText('One of its dates: schedules use their Sunday hours.');
    const preview = status.closest('[role="status"]');
    if (!(preview instanceof HTMLElement)) throw new Error('no preview');
    expect(preview).toHaveTextContent('Bedtime: 9:00 PM to 7:00 AM');
    expect(within(preview).getByRole('link', { name: 'Bedtime' })).toHaveAttribute(
      'href',
      '/schedules/4',
    );
    fireEvent.change(screen.getByLabelText('Preview a date'), { target: { value: '2026-10-14' } });
    expect(await screen.findByText('Not one of its dates: a normal Wednesday.')).toBeVisible();
    expect(screen.getByText('No schedule starts that day.')).toBeVisible();
  });

  it('deletes the holiday after asking, and goes back to the holidays', async () => {
    serveDetail();
    servePreview();
    server.use(http.delete('/api/v1/holidays/1', () => notice('holidays.delete.done')));
    const { router } = renderDetail();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete holiday' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete Snow Day and all its dates?');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete holiday' }));
    expect(await screen.findByText('rules page')).toBeInTheDocument();
    expect(router.state.location.hash).toBe('#holidays');
  });
});
