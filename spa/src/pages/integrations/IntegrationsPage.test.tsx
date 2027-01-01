import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';

import type { IntegrationSummary } from '@/api/endpoints/integrations';
import { ADMIN_FOLDERS } from '@/integrations/admin';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { IntegrationsPage } from './IntegrationsPage';

const summary = (over: Partial<IntegrationSummary>): IntegrationSummary => ({
  key: 'youtube',
  name: 'YouTube',
  enabled: true,
  people: ['Ava', 'Ben'],
  waiting: 0,
  ...over,
});

function serve(items: IntegrationSummary[]) {
  server.use(http.get('/api/v1/integrations', () => HttpResponse.json({ items })));
}

it('says what each does, who for, what waits, and opens it', async () => {
  serve([
    summary({ waiting: 2 }),
    summary({ key: 'crunchyroll', name: 'Crunchyroll', enabled: false, people: [] }),
  ]);
  renderPage(<IntegrationsPage />);

  const row = async (text: string) => {
    const rows = await screen.findAllByRole('listitem');
    return within(rows.find((item) => item.textContent.startsWith(text)) ?? document.body);
  };
  const on = await row('YouTube');
  expect(
    on.getByText('Only channels and videos you approve. For Ava and Ben.'),
  ).toBeInTheDocument();
  expect(on.getByText('2 waiting')).toBeInTheDocument();
  expect(on.getByText('On')).toBeInTheDocument();
  expect(on.getByRole('link', { name: 'Open YouTube' })).toHaveAttribute(
    'href',
    '/integrations/youtube',
  );

  const off = await row('Crunchyroll');
  expect(off.getByText('Only shows you approve.')).toBeInTheDocument();
  expect(off.getByText('Off')).toBeInTheDocument();
  expect(off.queryByText(/waiting/)).not.toBeInTheDocument();
});

it('says what Away from home does and which children it is on for', async () => {
  serve([summary({ key: 'away-from-home', name: 'Away from home', people: ['Ava'] })]);
  renderPage(<IntegrationsPage />);

  expect(await screen.findByText(/^Keeps children's phones .+ For Ava\.$/)).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Open Away from home' })).toHaveAttribute(
    'href',
    '/integrations/away-from-home',
  );
});

it('has a line for every integration folder', async () => {
  serve(ADMIN_FOLDERS.map(({ key }) => summary({ key, name: key, people: [] })));
  renderPage(<IntegrationsPage />);

  for (const row of await screen.findAllByRole('listitem')) {
    expect(within(row).getByText(/^Only .+ you approve\.$/)).toBeInTheDocument();
  }
});
