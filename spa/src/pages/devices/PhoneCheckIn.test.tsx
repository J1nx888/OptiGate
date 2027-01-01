import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CheckInState } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { managedPhone, peer } from './phoneFixtures';
import { PhoneStatusCard } from './PhoneStatusCard';

const button = () => screen.getByRole('button', { name: 'Check in now' });

const renderCard = (check_in: CheckInState | null, on = true) =>
  renderPage(<PhoneStatusCard peer={peer()} on={on} managed={managedPhone({ check_in })} />);

describe('Check in now', () => {
  it('asks the phone', async () => {
    let asked = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/check-in', () => {
        asked += 1;
        return HttpResponse.json({
          notice: { code: 'managed.check_in.asked', text: 'Asked.', params: {}, level: 'success' },
        });
      }),
    );
    renderCard(null);

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await userEvent.click(button());

    await waitFor(() => {
      expect(asked).toBe(1);
    });
  });

  it('while it waits, reads the device until the box has an answer', async () => {
    let reads = 0;
    server.use(
      http.get('/api/v1/devices/1', () => {
        reads += 1;
        return HttpResponse.json({});
      }),
    );
    renderCard('waiting');

    expect(button()).toBeDisabled();
    expect(screen.getByRole('alert')).toHaveTextContent(/Asking the phone/);
    await waitFor(() => {
      expect(reads).toBeGreaterThan(0);
    });
  });

  it.each([
    ['answered', /The phone checked in/],
    ['not_reporting', /its report didn't arrive/],
    ['unreachable', /The phone didn't answer/],
  ] as const)('says how it went: %s', (state, text) => {
    renderCard(state);

    expect(screen.getByRole('alert')).toHaveTextContent(text);
    expect(button()).toBeEnabled();
  });

  it('is not offered while Away from home is off: the phone cannot reach the box', () => {
    renderCard(null, false);

    expect(screen.queryByRole('button', { name: 'Check in now' })).not.toBeInTheDocument();
  });
});
