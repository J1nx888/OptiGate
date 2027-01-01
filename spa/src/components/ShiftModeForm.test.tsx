import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { ShiftModeForm } from './ShiftModeForm';

const SCHOOL = { id: 5, name: 'School' };
const FREE_TIME = { id: 6, name: 'Free Time' };

function setup(later = [SCHOOL, FREE_TIME]) {
  const sent: unknown[] = [];
  server.use(
    http.post('/api/v1/schedule-overrides', async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(
        {
          notice: {
            code: 'overrides.add.done',
            text: 'School is on for 30 minutes.',
            params: { name: 'School', expires_at: '2026-09-29T20:00:00Z' },
            level: 'success',
          },
        },
        { status: 201 },
      );
    }),
  );
  renderPage(
    <NewerAnswer first={[SCHOOL, FREE_TIME]} next={later}>
      {(schedules) => <ShiftModeForm target="user:1" schedules={schedules} invalidate={[]} />}
    </NewerAnswer>,
  );
  return sent;
}

afterEach(() => {
  vi.useRealTimers();
});

describe('ShiftModeForm', () => {
  it('a schedule deleted meanwhile gives way to the first one left', async () => {
    const sent = setup([FREE_TIME]);
    await userEvent.click(screen.getByRole('button', { name: '30m' }));
    await userEvent.click(screen.getByRole('button', { name: 'newer answer' }));
    await userEvent.click(screen.getByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 6, target: 'user:1', duration_minutes: 30 }]);
    });
  });

  it('"rest of day" ends at midnight, not in 24 hours (internal #463)', async () => {
    const sent = setup();
    await userEvent.click(screen.getByRole('button', { name: 'rest of day' }));
    expect(screen.getByLabelText('Or until')).toHaveValue('00:00');
    expect(screen.getByLabelText('Minutes')).toHaveValue(null);
    await userEvent.click(screen.getByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', until_time: '00:00' }]);
    });
  });

  it('a quick button shows as picked and fills in when it ends', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-09-29T18:10:00Z') });
    setup();
    // 2:10 PM in the household's zone.
    await waitFor(() => {
      expect(screen.getByLabelText('Or until')).toHaveValue('16:10');
    });
    expect(screen.getByRole('button', { name: '2h' })).toHaveAttribute('aria-pressed', 'true');

    await userEvent.click(screen.getByRole('button', { name: '4h' }));
    expect(screen.getByLabelText('Or until')).toHaveValue('18:10');
    expect(screen.getByLabelText('Minutes')).toHaveValue(240);
    expect(screen.getByRole('button', { name: '4h' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: '2h' })).toHaveAttribute('aria-pressed', 'false');

    await userEvent.clear(screen.getByLabelText('Minutes'));
    expect(screen.getByLabelText('Or until')).toHaveValue('');
    await userEvent.type(screen.getByLabelText('Minutes'), '45');
    expect(screen.getByLabelText('Or until')).toHaveValue('14:55');
    expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
  });

  it('sends minutes by default; a typed time empties them, a quick button sets them', async () => {
    const sent = setup();
    const minutes = screen.getByLabelText('Minutes');
    expect(minutes).toHaveValue(120);
    fireEvent.change(screen.getByLabelText('Or until'), { target: { value: '16:00' } });
    expect(minutes).toHaveValue(null);
    await userEvent.click(screen.getByRole('button', { name: '30m' }));
    expect(minutes).toHaveValue(30);
    await userEvent.click(screen.getByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', duration_minutes: 30 }]);
    });
    // The toast shows the end time in the household zone (D12-3).
    expect(
      await screen.findByText('School is on until 09/29/2026, 4:00 PM EDT.'),
    ).toBeInTheDocument();
  });

  it('an end time is sent instead of the minutes', async () => {
    const sent = setup();
    fireEvent.change(screen.getByLabelText('Or until'), { target: { value: '16:00' } });
    await userEvent.click(screen.getByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', until_time: '16:00' }]);
    });
  });

  it('"until it starts on its own" sends only until_start, for the picked schedule', async () => {
    const sent = setup();
    await userEvent.click(screen.getByRole('combobox', { name: 'Schedule' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Free Time' }));
    fireEvent.change(screen.getByLabelText('Or until'), { target: { value: '16:00' } });
    await userEvent.click(
      screen.getByRole('button', { name: 'Use it until it next starts by itself' }),
    );
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 6, target: 'user:1', until_start: true }]);
    });
  });
});
