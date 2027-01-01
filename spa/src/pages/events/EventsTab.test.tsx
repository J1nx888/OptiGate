import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { EventsResponse, SystemEvent } from '@/api/endpoints/events';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { EventsTab } from './EventsTab';

const ev = (id: number, ts: string, severity: SystemEvent['severity'], message: string) => ({
  id,
  ts,
  source: severity === 'info' ? 'network_sweep' : 'technitium_sync',
  severity,
  message,
});

const events: SystemEvent[] = [
  ev(3, '2026-09-24T20:00:05Z', 'recovery', 'Technitium sync recovered'),
  ev(2, '2026-09-24T19:00:00Z', 'info', 'New device seen'),
  ev(1, '2026-09-24T18:00:00Z', 'error', 'Technitium sync failed: connection refused'),
];

function serve(body: EventsResponse, status = 200) {
  server.use(http.get('/api/v1/events', () => HttpResponse.json(body, { status })));
}

/** What the shown events say, in the page's order. */
const messages = () =>
  screen
    .getAllByRole('listitem')
    .map((row) => events.find((event) => row.textContent.includes(event.message))?.message);

describe('EventsTab', () => {
  it('lists events newest first, with the time, the source and what kind it is', async () => {
    serve({ items: events, limit: 200 });
    renderPage(<EventsTab />);
    expect(await screen.findByText('Technitium sync recovered')).toBeInTheDocument();
    expect(messages()).toEqual([
      'Technitium sync recovered',
      'New device seen',
      'Technitium sync failed: connection refused',
    ]);
    // America/New_York (the test meta default), with seconds.
    expect(screen.getByText('09/24/2026, 4:00:05 PM EDT')).toBeInTheDocument();
    for (const label of ['Fixed', 'Change', 'Problem']) {
      expect(screen.getByText(label, { selector: '.MuiChip-label' })).toBeInTheDocument();
    }
    expect(screen.getAllByText(/^· DNS server$/)).toHaveLength(2);
    expect(screen.getByText(/^· Looking for devices$/)).toBeInTheDocument();
    expect(screen.queryByText(/Showing the most recent/)).not.toBeInTheDocument();
  });

  it('searches without another request', async () => {
    let requests = 0;
    server.use(
      http.get('/api/v1/events', () => {
        requests++;
        return HttpResponse.json({ items: events, limit: 200 });
      }),
    );
    renderPage(<EventsTab />);
    await userEvent.type(
      await screen.findByRole('searchbox', { name: 'Search events…' }),
      'refused',
    );
    expect(messages()).toEqual(['Technitium sync failed: connection refused']);
    expect(requests).toBe(1);
  });

  it('the search takes words of the source and the message, with OR and a tip', async () => {
    serve({ items: events, limit: 200 });
    renderPage(<EventsTab />);
    const box = await screen.findByRole('searchbox', { name: 'Search events…' });
    expect(box).toHaveAccessibleDescription(/All words must match/);
    await userEvent.type(box, 'technitium_sync failed');
    expect(messages()).toEqual(['Technitium sync failed: connection refused']);
    await userEvent.clear(box);
    await userEvent.type(box, '"dns server" failed');
    expect(messages()).toEqual(['Technitium sync failed: connection refused']);
    await userEvent.clear(box);
    await userEvent.type(box, 'recovered OR device');
    expect(messages()).toEqual(['Technitium sync recovered', 'New device seen']);
  });

  it('the search finds the words shown, not only the recorded ones', async () => {
    const recorded =
      'Network link eth0 came up at 100 Mb/s full duplex -- usually a cable or port problem';
    serve({ items: [ev(4, '2026-09-24T21:00:00Z', 'error', recorded), ...events], limit: 200 });
    renderPage(<EventsTab />);
    await userEvent.type(
      await screen.findByRole('searchbox', { name: 'Search events…' }),
      '"duplex. That\'s usually a cable"',
    );
    expect(screen.getByText(/came up at 100 Mb/)).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
  });

  it('shows the problems with how they ended, or the changes', async () => {
    serve({ items: events, limit: 200 });
    renderPage(<EventsTab />);
    const choose = async (kind: string) => {
      await userEvent.click(await screen.findByRole('combobox', { name: 'Show' }));
      await userEvent.click(await screen.findByRole('option', { name: kind }));
    };
    await choose('Problems');
    expect(messages()).toEqual([
      'Technitium sync recovered',
      'Technitium sync failed: connection refused',
    ]);
    await choose('Changes');
    expect(messages()).toEqual(['New device seen']);
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search events…' }), 'refused');
    expect(screen.getByText('No event like that.')).toBeInTheDocument();
  });

  it('an entry nobody has other words for is shown as it was recorded', async () => {
    const old: SystemEvent = {
      ...ev(9, '2026-01-02T10:00:00Z', 'error', 'old_part -- old words {x}'),
      source: 'old_part',
    };
    serve({ items: [old], limit: 200 });
    renderPage(<EventsTab />);
    expect(await screen.findByText('old_part -- old words {x}')).toBeInTheDocument();
    expect(screen.getByText(/^· old_part$/)).toBeInTheDocument();
  });

  it('shows the empty state with a link to Health', async () => {
    serve({ items: [], limit: 200 });
    renderPage(<EventsTab />);
    expect(await screen.findByText('No events recorded yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Health' })).toHaveAttribute(
      'href',
      '/system?tab=health',
    );
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();
  });

  it('says when the list is cut off at the limit', async () => {
    serve({ items: events, limit: 3 });
    renderPage(<EventsTab />);
    expect(await screen.findByText('Showing the most recent 3 events.')).toBeInTheDocument();
  });

  it('shows a load error with Retry', async () => {
    serve(
      { error: { code: 'server.internal', text: 'x', params: {} } } as unknown as EventsResponse,
      500,
    );
    renderPage(<EventsTab />);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Something went wrong on the dashboard.');
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
