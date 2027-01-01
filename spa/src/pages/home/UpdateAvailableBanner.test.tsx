import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { UpdateAvailableBanner } from './UpdateAvailableBanner';

describe('UpdateAvailableBanner (internal #749)', () => {
  it('names the new version with a way to the Settings card', async () => {
    server.use(
      http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, update_available: '2.0.1' })),
    );
    renderPage(<UpdateAvailableBanner />);
    expect(await screen.findByText('OptiGate 2.0.1 is available.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See the update' })).toHaveAttribute(
      'href',
      '/system?tab=settings#updates',
    );
  });

  it('shows nothing without a newer version', async () => {
    const { container } = renderPage(<UpdateAvailableBanner />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(container).toBeEmptyDOMElement();
  });
});
