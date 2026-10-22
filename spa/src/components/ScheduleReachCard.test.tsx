import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { Blocking, ReachingSchedule } from '@/api/endpoints/users';
import type { ReachTarget } from '@/schedules/links';
import { renderWithRouter } from '@/test/renderWithProviders';

import { ScheduleReachCard } from './ScheduleReachCard';

const schedule = (over: Partial<ReachingSchedule>): ReachingSchedule => ({
  id: 7,
  name: 'School',
  time_zone: 'America/New_York',
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 2,
  windows: [{ days: ['mon', 'tue', 'wed', 'thu', 'fri'], start_time: '08:00', end_time: '15:00' }],
  targets: { everyone: false, users: [], groups: [], devices: [] },
  on_now: false,
  until: null,
  shifted: false,
  category_ids: [3, 4],
  via: [{ kind: 'group', group_name: 'TVs' }],
  ...over,
});

const BLOCKING: Blocking = {
  schedules: [
    schedule({ id: 9, name: 'Bedtime', lockout_all: true, via: [{ kind: 'everyone' }] }),
    schedule({ on_now: true, until: '2026-10-12T19:00:00Z' }),
  ],
  blocked_categories: [
    {
      category: null,
      schedule_id: 9,
      via: [{ kind: 'everyone' }],
      now: false,
      until: null,
      note: null,
    },
    {
      category: { id: 3, name: 'Games' },
      schedule_id: null,
      via: [{ kind: 'person', person_name: 'Alex' }, { kind: 'assigned' }],
      now: true,
      until: null,
      note: null,
    },
    {
      category: { id: 5, name: 'Video' },
      schedule_id: null,
      via: [{ kind: 'assigned' }],
      now: true,
      until: null,
      note: 'empty',
    },
    {
      category: { id: 3, name: 'Games' },
      schedule_id: 7,
      via: [{ kind: 'group', group_name: 'TVs' }],
      now: true,
      until: '2026-10-12T19:00:00Z',
      note: null,
    },
    {
      category: { id: 4, name: 'Huge' },
      schedule_id: 7,
      via: [{ kind: 'group', group_name: 'TVs' }],
      now: true,
      until: '2026-10-12T19:00:00Z',
      note: 'too_large',
    },
  ],
};

function render(target: ReachTarget, blocking: Blocking = BLOCKING, ignored = false) {
  renderWithRouter([
    {
      path: '/',
      element: (
        <ScheduleReachCard
          target={target}
          name="Lounge TV"
          from="device:3"
          blocking={blocking}
          tableId="testSchedulesTable"
          ignored={ignored}
        />
      ),
    },
  ]);
}

const line = () => {
  const p = screen.getByText('Blocked at all times:').closest('p');
  if (!(p instanceof HTMLElement)) throw new Error('no line');
  return p;
};

describe('ScheduleReachCard (internal #256)', () => {
  it('one line for what is blocked at all times, then each schedule with its categories named', async () => {
    render('device');
    const table = await screen.findByRole('table', { name: 'Schedules' });
    expect(screen.getByRole('heading', { name: 'Schedules (2)' })).toBeInTheDocument();
    // Each category once: no row per reason.
    expect(
      within(line())
        .getAllByRole('link')
        .map((a) => a.textContent),
    ).toEqual(['Games', 'Video']);
    expect(within(line()).getByRole('link', { name: 'Games' })).toHaveAttribute(
      'href',
      '/categories/3?from=device:3',
    );
    // How it reaches the device is named unless it is assigned to it.
    expect(line()).toHaveTextContent('Games(Their person, Alex)');
    expect(line()).toHaveTextContent('Video(empty)');

    const school = within(table).getByRole('row', { name: /School/ });
    expect(within(school).getByRole('link', { name: 'School' })).toHaveAttribute(
      'href',
      '/schedules/7?from=device:3',
    );
    expect(
      within(school)
        .getAllByRole('link')
        .map((a) => a.textContent),
    ).toEqual(['School', 'Games', 'Huge']);
    expect(school).toHaveTextContent('Huge(not enforced)');
    expect(school).toHaveTextContent('Their group, TVs');
    expect(within(school).getByText('Active now')).toBeInTheDocument();
    const bedtime = within(table).getByRole('row', { name: /Bedtime/ });
    expect(bedtime).toHaveTextContent('Everything');
    expect(
      screen.getByText(/assigned to its person or group, or assigned to this device/),
    ).toBeVisible();
  });

  it('a group: "Assigned to the group" and its own hint', async () => {
    render('group', {
      schedules: [
        schedule({ via: [{ kind: 'assigned' }, { kind: 'device', device_name: 'Den' }] }),
      ],
      blocked_categories: [],
    });
    const row = (await screen.findAllByRole('row'))[1];
    if (!row) throw new Error('no row');
    expect(row).toHaveTextContent('Assigned to the group');
    expect(row).toHaveTextContent('Device Den');
    expect(row).toHaveTextContent('No categories');
    expect(screen.getByText('No category is blocked for Lounge TV at all times.')).toBeVisible();
    expect(
      screen.getByText(/assigned to the group, or assigned to one of its devices/),
    ).toBeVisible();
  });

  it('nothing reaches it: says so and links to Schedules; ignored: warns', async () => {
    render('device', { schedules: [], blocked_categories: [] }, true);
    expect(await screen.findByRole('link', { name: 'Schedules' })).toHaveAttribute(
      'href',
      '/schedules',
    );
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent(/none of this is enforced/);
  });
});
