import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { BlockedCategoryRow, ReachingSchedule, UserDetail } from '@/api/endpoints/users';
import { zoneAbbreviation } from '@/datetime/format';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

const homework: ReachingSchedule = {
  id: 5,
  name: 'Homework',
  time_zone: 'America/New_York',
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 2,
  windows: [{ days: ['mon', 'tue', 'wed', 'thu', 'fri'], start_time: '16:00', end_time: '18:00' }],
  via: [{ kind: 'assigned' }],
  targets: { everyone: false, users: [{ id: 1, name: 'Alex' }], groups: [], devices: [] },
  on_now: false,
  until: null,
  on_devices: [],
  shifted: false,
  category_ids: [2, 4],
};

const blocked = (over: Partial<BlockedCategoryRow>): BlockedCategoryRow => ({
  category: { id: 2, name: 'Games' },
  schedule_id: null,
  via: [{ kind: 'assigned' }],
  now: true,
  until: null,
  note: null,
  ...over,
});

function show(over: Partial<UserDetail> = {}) {
  serveChild(detail(over));
  renderPage(<UserDetailPage />, { path: '/users/1?tab=schedules', pattern: '/users/:userId' });
}

const rows = async () =>
  within(await screen.findByRole('list', { name: 'Schedules' })).getAllByRole('listitem');

describe('Schedules on a child page', () => {
  it('says what each does, who else it is for and until when it is on', async () => {
    show({
      schedules: [
        {
          ...homework,
          on_now: true,
          until: '2026-09-28T22:00:00Z',
          targets: {
            everyone: false,
            users: [
              { id: 1, name: 'Alex' },
              { id: 2, name: 'Ben' },
            ],
            groups: [{ id: 3, name: 'TVs' }],
            devices: [],
          },
        },
        {
          ...homework,
          id: 6,
          name: 'Bedtime',
          lockout_all: true,
          via: [{ kind: 'everyone' }],
          targets: { everyone: true, users: [], groups: [], devices: [] },
        },
        {
          ...homework,
          id: 7,
          name: 'Tablet time',
          category_count: 0,
          via: [{ kind: 'device', device_name: 'iPad' }],
          targets: {
            everyone: false,
            users: [{ id: 2, name: 'Ben' }],
            groups: [],
            devices: [{ id: 7, name: 'iPad' }],
          },
          on_now: true,
          on_devices: ['iPad'],
          shifted: true,
        },
      ],
      blocked_categories: [
        blocked({ schedule_id: 5 }),
        blocked({ schedule_id: 5, category: { id: 4, name: 'Social media' }, note: 'empty' }),
      ],
    });

    const [first, second, third] = await rows();
    expect(first).toHaveTextContent('Mon to Fri, 4:00 PM to 6:00 PM.');
    expect(first).toHaveTextContent('Blocks Games, Social media (empty).');
    expect(first).toHaveTextContent('For Alex, Ben, TVs.');
    expect(first).toHaveTextContent(/On now, until .*6:00 PM\./);
    expect(second).toHaveTextContent('No internet.For everyone.');
    expect(second).not.toHaveTextContent('On now');
    expect(third).toHaveTextContent(
      'For Ben, iPad. Here only on iPad.On now on iPad only. It was chosen for now',
    );
    expect(screen.getByRole('link', { name: 'Change Homework' })).toHaveAttribute(
      'href',
      '/schedules/5?from=user:1',
    );
  });

  it('keeps what is blocked at all times and the hours without a schedule', async () => {
    show({
      schedules: [homework],
      blocked_categories: [
        blocked({}),
        blocked({ category: { id: 3, name: 'Social' }, via: [{ kind: 'everyone' }] }),
      ],
      schedule_gaps: [
        {
          kind: 'user',
          id: 1,
          label: 'Alex',
          gaps: [{ start: '2026-09-29T00:00:00Z', end: '2026-09-29T00:30:00Z' }],
        },
      ],
    });

    const always = (await screen.findByText('Blocked at all times:')).closest('p');
    // "Assigned to them" goes unsaid.
    expect(always).toHaveTextContent(/^Blocked at all times: Games\W*Social\W*\(Everyone\)$/);
    expect(screen.getByRole('link', { name: 'Games' })).toHaveAttribute(
      'href',
      '/categories/2?from=user:1',
    );
    expect(screen.getByText(/No schedule is on/).closest('p')).toHaveTextContent(
      `No schedule is on Mon 8:00 PM–8:30 PM ${zoneAbbreviation('America/New_York')}. Then only what is blocked at all times applies to Alex.`,
    );
  });

  it('adds one for this child, and shows it', async () => {
    const sent: unknown[] = [];
    show();
    server.use(
      http.post('/api/v1/schedules', async ({ request }) => {
        sent.push(await request.json());
        serveChild(detail({ schedules: [homework] }));
        return notice('schedules.add.done', 'Added Homework.');
      }),
    );

    expect(await screen.findByText(/No schedule applies to Alex/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Add a schedule' }));
    const form = within(screen.getByRole('form', { name: 'Add a schedule' }));
    await userEvent.type(form.getByRole('textbox', { name: 'Name' }), 'Homework');
    await userEvent.click(form.getByRole('button', { name: 'Add schedule' }));

    expect(await rows()).toHaveLength(1);
    expect(sent).toEqual([
      expect.objectContaining({
        name: 'Homework',
        access: { is_global: false, user_ids: [1], group_ids: [], device_ids: [] },
      }),
    ]);
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a schedule' })).not.toBeInTheDocument();
    });
  });

  it("adds one in the household's time zone, however early the form is opened", async () => {
    const zones: unknown[] = [];
    const opened = new EventTarget();
    const waiting = new Promise((resolve) => {
      opened.addEventListener('click', resolve);
    });
    server.use(
      http.get('/api/v1/meta', async () => {
        await waiting;
        return HttpResponse.json(meta);
      }),
      http.post('/api/v1/schedules', async ({ request }) => {
        zones.push(((await request.json()) as { time_zone: string }).time_zone);
        return notice('schedules.add.done', 'Added Homework.');
      }),
    );
    show();

    await userEvent.click(await screen.findByRole('button', { name: 'Add a schedule' }));
    opened.dispatchEvent(new Event('click'));
    const form = within(await screen.findByRole('form', { name: 'Add a schedule' }));
    await userEvent.type(form.getByRole('textbox', { name: 'Name' }), 'Homework');
    await userEvent.click(form.getByRole('button', { name: 'Add schedule' }));

    await waitFor(() => {
      expect(zones).toEqual([meta.household_time_zone]);
    });
  });
});
