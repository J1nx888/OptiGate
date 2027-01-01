import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { ManagedBypass } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneBypassAlert, PhoneBypassSection } from './PhoneBypass';

const SINCE = '2026-12-13T19:10:00Z';
const UNTIL = '2026-12-13T23:10:00Z';

const renderSection = (bypass: ManagedBypass) =>
  renderPage(
    <>
      {bypass.active && <PhoneBypassAlert deviceId={1} active={bypass.active} />}
      <PhoneBypassSection bypass={bypass} />
    </>,
  );

describe('the emergency bypass', () => {
  it('says how it works while none is on', () => {
    renderSection({ active: null, recent: [] });

    expect(
      screen.getByText(/Emergency: OptiGate is down, with the parent code/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restore filtering now' })).not.toBeInTheDocument();
  });

  it('while one is on shows it and restores filtering', async () => {
    let asked = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/bypass/restore', () => {
        asked += 1;
        return HttpResponse.json({
          notice: {
            code: 'managed.bypass.restore_requested',
            text: 'Done.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    renderSection({
      active: { since: SINCE, until: UNTIL, code: 'parent_code', restore_requested: false },
      recent: [],
    });

    expect(screen.getByRole('alert')).toHaveTextContent(/filtering is off on the phone since/);
    expect(screen.getByRole('alert')).toHaveTextContent(/Turned off with the parent code/);
    await userEvent.click(screen.getByRole('button', { name: 'Restore filtering now' }));

    await waitFor(() => {
      expect(asked).toBe(1);
    });
  });

  it('until OptiGate is back, once asked, waits for the phone', () => {
    renderSection({
      active: { since: SINCE, until: null, code: 'recovery_code', restore_requested: true },
      recent: [],
    });

    expect(screen.getByRole('alert')).toHaveTextContent(/until OptiGate is back/);
    expect(screen.getByText(/at its next check-in/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restore filtering now' })).not.toBeInTheDocument();
  });

  it('lists the past ones and how they ended', () => {
    renderSection({
      active: null,
      recent: [
        { since: SINCE, until: null, ended: UNTIL, code: 'parent_code', ending: 'box_back' },
      ],
    });

    expect(screen.getByText('Past emergencies')).toBeInTheDocument();
    expect(screen.getByRole('listitem')).toHaveTextContent(/ended when OptiGate was back/);
  });
});
