import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { CheckinsStoppedBanner } from './CheckinsStoppedBanner';

function serveStopped(...labels: string[]) {
  const phones = labels.map((label, index) => ({
    device_id: index + 1,
    label,
    last_check_in: '2026-12-21T07:00:00Z',
  }));
  server.use(
    http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, checkins_stopped: phones })),
  );
}

describe('CheckinsStoppedBanner', () => {
  it('names each phone that stopped checking in, with a way to its page', async () => {
    serveStopped('Kid Tablet', 'Kid Phone');
    renderPage(<CheckinsStoppedBanner />);

    expect(
      await screen.findByText(/^Kid Tablet stopped checking in: the last check-in was at/),
    ).toBeInTheDocument();
    expect(screen.getByText(/^Kid Phone stopped checking in/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Kid Tablet' })).toHaveAttribute(
      'href',
      '/devices/1#connection',
    );
  });

  it('shows nothing while every phone checks in', async () => {
    serveStopped();
    const { container } = renderPage(<CheckinsStoppedBanner />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(container).toBeEmptyDOMElement();
  });
});
