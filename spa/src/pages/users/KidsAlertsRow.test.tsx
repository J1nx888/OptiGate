import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AlertPerson } from '@/api/endpoints/kidsAlerts';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { KidsAlertsRow } from './KidsAlertsRow';

/** Serves the household view with one person; records every PUT. */
function serve(enabled: boolean, person: Partial<AlertPerson> = {}) {
  const sent: [string, unknown][] = [];
  server.use(
    http.get('/api/v1/settings/kids-alerts', () =>
      HttpResponse.json({
        enabled,
        text: 'title',
        people: [{ id: 4, name: 'Alex', on: false, devices_on: 0, ...person }],
      }),
    ),
    http.put('/api/v1/users/4/kids-alerts', async ({ request }) => {
      sent.push([new URL(request.url).pathname, await request.json()]);
      return HttpResponse.json({
        notice: { code: 'kids_alerts.person_on', text: 'On.', params: {}, level: 'success' },
      });
    }),
  );
  return sent;
}

const openRow = async () => {
  await userEvent.click(await screen.findByRole('button', { name: /^Change: Alerts on/ }));
};

describe('KidsAlertsRow (person)', () => {
  it('while the household is off, points to Settings instead of a switch', async () => {
    serve(false);
    renderPage(<KidsAlertsRow userId={4} name="Alex" />);
    await openRow();
    expect(await screen.findByRole('link', { name: 'Settings' })).toHaveAttribute(
      'href',
      '/system?tab=settings#child-alerts',
    );
    expect(screen.queryByRole('switch')).toBeNull();
  });

  it('switching on needs no popup', async () => {
    const sent = serve(true);
    renderPage(<KidsAlertsRow userId={4} name="Alex" />);
    await openRow();
    await userEvent.click(await screen.findByRole('switch', { name: 'Alerts on for Alex' }));
    await waitFor(() => {
      expect(sent).toEqual([['/api/v1/users/4/kids-alerts', { on: true }]]);
    });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('switching off a person whose devices have alerts asks first', async () => {
    const sent = serve(true, { on: true, devices_on: 2 });
    renderPage(<KidsAlertsRow userId={4} name="Alex" />);
    await openRow();
    expect(await screen.findByText('2 devices have alerts on.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('switch', { name: 'Alerts on for Alex' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent("2 of Alex's devices have alerts on.");
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([['/api/v1/users/4/kids-alerts', { on: false }]]);
    });
  });
});
