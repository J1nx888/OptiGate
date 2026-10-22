import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { ShiftModeForm } from './ShiftModeForm';

function setup() {
  const sent: unknown[] = [];
  server.use(
    http.post('/api/v1/schedule-overrides', async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(
        {
          notice: {
            code: 'overrides.add.done',
            text: '"School" forced active for 30 minutes.',
            params: { name: 'School', expires_at: '2026-09-29T20:00:00Z' },
            level: 'success',
          },
        },
        { status: 201 },
      );
    }),
  );
  renderPage(
    <ShiftModeForm
      target="user:1"
      schedules={[
        { id: 5, name: 'School' },
        { id: 6, name: 'Free Time' },
      ]}
      invalidate={[]}
    />,
  );
  return sent;
}

describe('ShiftModeForm', () => {
  it('sends minutes by default; a quick button sets them and clears the time', async () => {
    const sent = setup();
    const minutes = screen.getByLabelText('Minutes');
    expect(minutes).toHaveValue(120);
    await userEvent.type(screen.getByLabelText('Or until'), '16:00');
    await userEvent.click(screen.getByRole('button', { name: '30m' }));
    expect(minutes).toHaveValue(30);
    expect(screen.getByLabelText('Or until')).toHaveValue('');
    await userEvent.click(screen.getByRole('button', { name: 'Shift now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', duration_minutes: 30 }]);
    });
    // The toast shows the end time in the household zone (D12-3).
    expect(
      await screen.findByText('"School" forced active until 09/29/2026, 4:00 PM EDT.'),
    ).toBeInTheDocument();
  });

  it('an end time is sent instead of the minutes', async () => {
    const sent = setup();
    await userEvent.type(screen.getByLabelText('Or until'), '16:00');
    await userEvent.click(screen.getByRole('button', { name: 'Shift now' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 5, target: 'user:1', until_time: '16:00' }]);
    });
  });

  it('"until it starts on its own" sends only until_start, for the picked schedule', async () => {
    const sent = setup();
    await userEvent.click(screen.getByRole('combobox', { name: 'Schedule' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Free Time' }));
    await userEvent.type(screen.getByLabelText('Or until'), '16:00');
    await userEvent.click(screen.getByRole('button', { name: 'Shift until it starts on its own' }));
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 6, target: 'user:1', until_start: true }]);
    });
  });
});
