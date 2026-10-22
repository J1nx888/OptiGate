import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { EventsResponse, SystemEvent } from '@/api/endpoints/events';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { EventsPage } from './EventsPage';

const ev = (id: number, ts: string, severity: SystemEvent['severity'], message: string) => ({
  id,
  ts,
  source: severity === 'info' ? 'network_sweep' : 'adguard_sync',
  severity,
  message,
});

const events: SystemEvent[] = [
  ev(3, '2026-09-24T20:00:05Z', 'recovery', 'AdGuard sync recovered'),
  ev(2, '2026-09-24T19:00:00Z', 'info', 'New device seen'),
  ev(1, '2026-09-24T18:00:00Z', 'error', 'AdGuard sync failed: connection refused'),
];

function serve(body: EventsResponse, status = 200) {
  server.use(http.get('/api/v1/events', () => HttpResponse.json(body, { status })));
}

function messageColumn() {
  return screen
    .getAllByRole('row')
    .slice(1)
    .map((row) => within(row).getAllByRole('cell')[3]?.textContent);
}

describe('EventsPage', () => {
  it('lists events newest first with household-zone timestamps and severity chips', async () => {
    serve({ items: events, limit: 200 });
    renderPage(<EventsPage />);
    expect(await screen.findByText('AdGuard sync recovered')).toBeInTheDocument();
    expect(messageColumn()).toEqual([
      'AdGuard sync recovered',
      'New device seen',
      'AdGuard sync failed: connection refused',
    ]);
    // America/New_York (the test meta default), with seconds.
    expect(screen.getByText('09/24/2026, 4:00:05 PM EDT')).toBeInTheDocument();
    for (const label of ['recovery', 'info', 'error']) {
      expect(screen.getByText(label, { selector: '.MuiChip-label' })).toBeInTheDocument();
    }
    expect(screen.getAllByText('adguard_sync', { selector: 'code' })).toHaveLength(2);
    expect(screen.queryByText(/Showing the most recent/)).not.toBeInTheDocument();
  });

  it('filters rows client-side without another request', async () => {
    let requests = 0;
    server.use(
      http.get('/api/v1/events', () => {
        requests++;
        return HttpResponse.json({ items: events, limit: 200 });
      }),
    );
    renderPage(<EventsPage />);
    await userEvent.type(
      await screen.findByRole('searchbox', { name: 'Search events…' }),
      'refused',
    );
    expect(messageColumn()).toEqual(['AdGuard sync failed: connection refused']);
    expect(requests).toBe(1);
  });

  it('words in different columns combine (source + message), with OR and a tip', async () => {
    serve({ items: events, limit: 200 });
    renderPage(<EventsPage />);
    const box = await screen.findByRole('searchbox', { name: 'Search events…' });
    expect(box).toHaveAccessibleDescription(/All words must match/);
    await userEvent.type(box, 'adguard_sync failed');
    expect(messageColumn()).toEqual(['AdGuard sync failed: connection refused']);
    await userEvent.clear(box);
    await userEvent.type(box, 'recovered OR device');
    expect(messageColumn()).toEqual(['AdGuard sync recovered', 'New device seen']);
  });

  it('sorts by When and remembers the order', async () => {
    serve({ items: events, limit: 200 });
    const { unmount } = renderPage(<EventsPage />);
    await screen.findByText('AdGuard sync recovered');
    await userEvent.click(screen.getByRole('button', { name: 'When' })); // ascending
    expect(messageColumn()[0]).toBe('AdGuard sync failed: connection refused');
    unmount();
    renderPage(<EventsPage />);
    await screen.findByText('AdGuard sync recovered');
    expect(messageColumn()[0]).toBe('AdGuard sync failed: connection refused');
  });

  it('shows the empty state with a link to Health (classic page until it moves)', async () => {
    serve({ items: [], limit: 200 });
    renderPage(<EventsPage />);
    expect(await screen.findByText('No events recorded yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Health' })).toHaveAttribute('href', '/health');
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();
  });

  it('says when the list is cut off at the limit', async () => {
    serve({ items: events, limit: 3 });
    renderPage(<EventsPage />);
    expect(await screen.findByText('Showing the most recent 3 events.')).toBeInTheDocument();
  });

  it('shows a load error with Retry', async () => {
    serve(
      { error: { code: 'server.internal', text: 'x', params: {} } } as unknown as EventsResponse,
      500,
    );
    renderPage(<EventsPage />);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Something went wrong on the dashboard.');
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
