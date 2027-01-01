import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { KidsAlertsView } from '@/api/endpoints/kidsAlerts';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { ChildAlertsSetting } from './ChildAlertsSetting';

const view = (over: Partial<KidsAlertsView> = {}): KidsAlertsView => ({
  enabled: false,
  text: 'title',
  people: [
    { id: 1, name: 'Alex', on: false, devices_on: 0 },
    { id: 2, name: 'Sam', on: false, devices_on: 0 },
  ],
  ...over,
});

/** Serves the view; records every PUT body. */
function serve(body: KidsAlertsView) {
  const sent: unknown[] = [];
  server.use(
    http.get('/api/v1/settings/kids-alerts', () => HttpResponse.json(body)),
    http.put('/api/v1/settings/kids-alerts', async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({
        notice: { code: 'kids_alerts.on', text: 'Alerts are on.', params: {}, level: 'success' },
      });
    }),
  );
  return sent;
}

describe('ChildAlertsSetting', () => {
  it('switching on says what it means and asks who for, in one popup', async () => {
    const sent = serve(view());
    renderPage(<ChildAlertsSetting />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn on alerts…' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Google sees that a message reached the device');
    expect(dialog).toHaveTextContent('while the device is paused');
    const agree = within(dialog).getByRole('button', { name: 'I agree, turn on' });
    expect(agree).toBeDisabled();
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'Sam' }));
    await userEvent.click(agree);
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true, text: 'title', people: [2] }]);
    });
  });

  it('cancelling the popup sends nothing', async () => {
    const sent = serve(view());
    renderPage(<ChildAlertsSetting />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn on alerts…' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'Alex' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(sent).toEqual([]);
  });

  it('while on, shows who and how many devices, and changes the lock-screen text', async () => {
    const sent = serve(
      view({
        enabled: true,
        people: [
          { id: 1, name: 'Alex', on: true, devices_on: 2 },
          { id: 2, name: 'Sam', on: true, devices_on: 1 },
          { id: 3, name: 'Jordan', on: false, devices_on: 0 },
        ],
      }),
    );
    renderPage(<ChildAlertsSetting />);
    expect(await screen.findByText(/On for Alex, Sam \(3 devices\)/)).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'The name of what was approved' })).toBeChecked();
    await userEvent.click(screen.getByRole('radio', { name: /Something new is ready for you/ }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true, text: 'generic', people: [1, 2] }]);
    });
  });

  it('switching off warns that every device loses its alerts', async () => {
    const sent = serve(
      view({ enabled: true, people: [{ id: 1, name: 'Alex', on: true, devices_on: 2 }] }),
    );
    renderPage(<ChildAlertsSetting />);
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('2 devices have alerts on. Their alerts are removed.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false, text: 'title', people: [] }]);
    });
  });
});
