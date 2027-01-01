import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { InterceptionOffBanner } from './InterceptionOffBanner';

describe('InterceptionOffBanner (internal #142)', () => {
  it('says until when interception is off, with a way to Health', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          interception_off: {
            at: '2026-09-29T18:00:00Z',
            until: '2026-09-29T19:00:00Z',
            by: 'admin',
            unreadable: false,
          },
        }),
      ),
    );
    renderPage(<InterceptionOffBanner />);
    expect(
      await screen.findByText(
        'Filtering is off: nothing is being filtered. It turns back on at 09/29/2026, 3:00 PM EDT.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Health' })).toHaveAttribute(
      'href',
      '/system?tab=health#interception-switch',
    );
  });

  it('says an off with no end lasts until it is turned back on', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          interception_off: {
            at: '2026-09-29T18:00:00Z',
            until: null,
            by: 'admin',
            unreadable: false,
          },
        }),
      ),
    );
    renderPage(<InterceptionOffBanner />);
    expect(
      await screen.findByText(
        "Filtering is off: nothing is being filtered until it's turned back on.",
      ),
    ).toBeInTheDocument();
  });

  it('shows nothing while interception is on', async () => {
    const { container } = renderPage(<InterceptionOffBanner />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(container).toBeEmptyDOMElement();
  });
});
