import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AwayNotSeenBanner } from './AwayNotSeenBanner';

function serveDevices(...labels: string[]) {
  const devices = labels.map((label, index) => ({ device_id: index + 1, label }));
  server.use(
    http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, away_not_seen: devices })),
  );
}

describe('AwayNotSeenBanner (internal #214)', () => {
  it('names the protected devices not seen, with a way to the page', async () => {
    serveDevices('Kid Tablet', 'Kid Phone');
    renderPage(<AwayNotSeenBanner />);

    expect(
      await screen.findByText(
        "Kid Tablet and Kid Phone haven't checked in. They may be off or out of signal, or their VPN was turned off.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Away from home' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home',
    );
  });

  it('speaks of one device in the singular', async () => {
    serveDevices('Kid Tablet');
    renderPage(<AwayNotSeenBanner />);

    expect(
      await screen.findByText(/^Kid Tablet hasn't checked in\. It may be off/),
    ).toBeInTheDocument();
  });

  it('shows nothing while every device checks in', async () => {
    serveDevices();
    const { container } = renderPage(<AwayNotSeenBanner />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(container).toBeEmptyDOMElement();
  });
});
