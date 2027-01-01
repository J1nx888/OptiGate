import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { UserDetail } from '@/api/endpoints/users';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';
import { pausedBy } from '@/pages/home/pauseFixtures';

import { ChildCard } from './ChildCard';
import { childDevice, detail, notice, serveChild } from './childFixtures';

// Tuesday, 6:00 PM for the household (America/New_York).
const NOW = Date.parse('2026-09-15T22:00:00Z');

const freeTime = {
  id: 3,
  name: 'Free time',
  lockout_all: false,
  until: '2026-09-15T23:00:00Z',
  shifted: false,
  device: null,
};

function show(over: Partial<UserDetail> = {}) {
  const data = detail(over);
  serveChild(data);
  renderPage(<ChildCard data={data} asOf={NOW} />);
}

describe('the top of a child page', () => {
  it('says what is on, until when and what follows', async () => {
    show({
      now: {
        ...detail().now,
        schedules: [freeTime],
        then: { name: 'Bedtime', lockout_all: true },
      },
    });

    expect(await screen.findByRole('heading', { name: 'Alex', level: 1 })).toBeInTheDocument();
    expect(await screen.findByText(/^Free time until .*7:00 PM, then Bedtime$/)).toBeVisible();
  });

  it('says what follows on the one device a schedule is on for', async () => {
    show({
      now: {
        ...detail().now,
        schedules: [{ ...freeTime, device: { id: 7, name: 'iPad' } }],
        then: { name: 'Bedtime', lockout_all: true },
      },
    });

    expect(await screen.findByText(/^On iPad: Free time until .*, then Bedtime$/)).toBeVisible();
  });

  it('is online while any device is', async () => {
    show({
      devices: [
        childDevice({ last_seen_at: '2026-09-14T23:10:00Z' }),
        childDevice({ id: 8, online: true, last_seen_at: '2026-09-15T21:59:00Z' }),
      ],
    });

    expect(await screen.findByText('Online')).toBeInTheDocument();
    expect(screen.queryByText(/Last seen/)).not.toBeInTheDocument();
  });

  it('else says when the last device was seen, never "offline"', async () => {
    show({
      devices: [
        childDevice({ last_seen_at: '2026-09-12T12:00:00Z' }),
        childDevice({ id: 8, last_seen_at: '2026-09-14T23:10:00Z' }),
        childDevice({ id: 9 }),
      ],
    });

    expect(await screen.findByText('Last seen yesterday 7:10 PM')).toBeInTheDocument();
    expect(screen.queryByText(/online|offline/i)).not.toBeInTheDocument();
  });

  it('says nothing about devices never seen', async () => {
    show({ devices: [childDevice()] });

    await screen.findByRole('heading', { name: 'Alex' });
    expect(screen.queryByText(/Last seen|Online/)).not.toBeInTheDocument();
  });

  it('pauses after asking', async () => {
    const calls: string[] = [];
    show();
    server.use(
      http.post('/api/v1/users/1/pause', () => {
        calls.push('pause');
        return notice('users.pause.done', 'Paused the internet for 2 devices.');
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Pause Alex' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent("Pause the internet on all of Alex's devices?");
    expect(calls).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Pause' }));

    await waitFor(() => {
      expect(calls).toEqual(['pause']);
    });
  });

  it('says since when a paused child is paused, and resumes them', async () => {
    const calls: string[] = [];
    show({
      now: { ...detail().now, pause: pausedBy('person', 1, '2026-09-15T12:00:00Z') },
    });
    server.use(
      http.post('/api/v1/users/1/resume', () => {
        calls.push('resume');
        return notice('users.resume.done', 'Resumed 1 device.');
      }),
    );

    expect(await screen.findByText(/Internet paused since .*8:00 AM/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Resume Alex' }));

    await waitFor(() => {
      expect(calls).toEqual(['resume']);
    });
  });

  it('puts another schedule on', async () => {
    const sent: unknown[] = [];
    show({ override_schedules: [{ id: 5, name: 'School' }] });
    server.use(
      http.post('/api/v1/schedule-overrides', async ({ request }) => {
        sent.push(await request.json());
        return notice('overrides.add.done', 'School is on.');
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Use another schedule' }));
    const dialog = within(screen.getByRole('dialog', { name: 'Use another schedule' }));
    expect(dialog.getAllByRole('heading')).toHaveLength(1);
    expect(dialog.getByText(/^Put Alex on another schedule for a while/)).toBeInTheDocument();
    await userEvent.click(dialog.getByRole('button', { name: 'Use it now' }));

    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', duration_minutes: 120 }]);
    });
  });

  it('without a schedule to use, says why and where to add one', async () => {
    show();

    await userEvent.click(await screen.findByRole('button', { name: 'Use another schedule' }));

    const dialog = within(screen.getByRole('dialog'));
    expect(dialog.getByText(/There is no schedule for Alex to use yet/)).toBeInTheDocument();
    expect(dialog.getByRole('link', { name: 'Schedules' })).toHaveAttribute(
      'href',
      '/rules?tab=schedules',
    );
  });

  it('while another schedule is on, says so and can end it', async () => {
    const cancelled: string[] = [];
    show({
      override_schedules: [{ id: 5, name: 'School' }],
      active_override: { id: 9, schedule_name: 'Free Time', expires_at: '2026-09-29T20:00:00Z' },
    });
    server.use(
      http.delete('/api/v1/schedule-overrides/:id', ({ params }) => {
        cancelled.push(String(params.id));
        return notice('overrides.cancel.done', 'Stopped.');
      }),
    );

    const said = await screen.findByText(/Tue 4:00 PM/);
    expect(said.closest('p')).toHaveTextContent(
      'Free Time is on for Alex until Tue 4:00 PM. Their other schedules wait until it ends.',
    );
    expect(screen.queryByRole('button', { name: 'Use another schedule' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }));

    await waitFor(() => {
      expect(cancelled).toEqual(['9']);
    });
  });

  it('offers a message only to a child with a phone that can get it', async () => {
    show();
    server.use(
      http.get('/api/v1/users/1/messages', () => HttpResponse.json({ messages: [], phones: 1 })),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Send a message' }));

    const dialog = within(screen.getByRole('dialog', { name: 'Send a message' }));
    expect(dialog.getByRole('heading', { name: 'Message Alex' })).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: 'Send' })).toBeDisabled();
  });
});
