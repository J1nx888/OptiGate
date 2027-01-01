import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { SafetySearchPush } from './SafetySearchPush';

const LABEL = 'Push search alerts';

describe('SafetySearchPush', () => {
  it('shows search alerts listed only, and sends the choice to push them (internal #535)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/safety/searches', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: {
            code: 'managed.safety.search_push_set',
            text: 'Saved.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    renderPage(<SafetySearchPush deviceId={1} push={false} remote={false} />);

    expect(screen.getByRole('switch', { name: LABEL })).not.toBeChecked();
    expect(screen.getByText(/listed here only/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('switch', { name: LABEL }));

    await waitFor(() => {
      expect(sent).toEqual([{ push: true }]);
    });
  });

  it('is changed at home only', () => {
    renderPage(<SafetySearchPush deviceId={1} push remote />);

    expect(screen.getByRole('switch', { name: LABEL })).toBeDisabled();
  });
});
