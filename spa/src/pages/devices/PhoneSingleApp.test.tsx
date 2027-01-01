import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { ManagedSingleApp } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneSingleAppAlert } from './PhoneSingleApp';

const ACTIVE: NonNullable<ManagedSingleApp['active']> = {
  package: 'com.example.game',
  app: 'Block Game',
  since: '2026-12-15T19:10:00Z',
  end_requested: false,
};

describe('single-app mode', () => {
  it('while it is on shows the app and ends it', async () => {
    let asked = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/single-app/end', () => {
        asked += 1;
        return HttpResponse.json({
          notice: {
            code: 'managed.single_app.end_requested',
            text: 'Done.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    renderPage(<PhoneSingleAppAlert deviceId={1} active={ACTIVE} />);

    expect(screen.getByRole('alert')).toHaveTextContent(/Single-app mode is on since/);
    expect(screen.getByRole('alert')).toHaveTextContent(/Only Block Game and calls work/);
    await userEvent.click(screen.getByRole('button', { name: 'End single-app mode' }));

    await waitFor(() => {
      expect(asked).toBe(1);
    });
  });

  it('once asked, waits for the phone', () => {
    renderPage(<PhoneSingleAppAlert deviceId={1} active={{ ...ACTIVE, end_requested: true }} />);

    expect(screen.getByText(/at its next check-in/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'End single-app mode' })).not.toBeInTheDocument();
  });
});
