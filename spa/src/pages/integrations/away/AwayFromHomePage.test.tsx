import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';

import type { AwayView } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AwayFromHomePage } from './AwayFromHomePage';

function serve(enabled: boolean) {
  const view: AwayView = {
    setup: {
      enabled,
      endpoint: '',
      range: '10.214.0.0/24',
      not_seen_minutes: 15,
      asleep_minutes: 60,
      default_port: 51820,
    },
    alerts: { server: 'https://ntfy.sh', topic_set: false, token_set: false },
    ddns: {
      token_set: false,
      name: '',
      address: '',
      updated_at: '',
      checked_at: '',
      error: '',
      upkeep: null,
    },
    devices: [],
    app: null,
  };
  server.use(http.get('/api/v1/away-from-home', () => HttpResponse.json(view)));
}

it.each([
  [true, /^On\. Keeps children's phones filtered wherever they go/],
  [false, /^Off\. Children's phones aren't filtered when they leave the house\./],
])('says how it is now, and has its phones and settings (on: %s)', async (enabled, state) => {
  serve(enabled);
  renderPage(<AwayFromHomePage />);

  expect(screen.getByRole('heading', { name: 'Away from home', level: 1 })).toBeInTheDocument();
  expect(await screen.findByText(state)).toBeInTheDocument();
  expect(
    screen.getByRole('heading', { name: 'Phones protected away from home' }),
  ).toBeInTheDocument();
  expect(await screen.findByText('Protection away from home')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: '← All integrations' })).toHaveAttribute(
    'href',
    '/integrations',
  );
});
