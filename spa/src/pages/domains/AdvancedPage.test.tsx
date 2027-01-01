import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { PinExpectedResponse } from '@/api/endpoints/dnsPinning';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AdvancedPage } from './AdvancedPage';

const LIST: PinExpectedResponse = {
  entries: [
    { cidr: '23.246.0.0/18', note: 'Netflix video servers', created_at: '2026-11-03T12:00:00Z' },
    {
      cidr: '89.106.19.0/24',
      note: 'Most likely the Bark parental app',
      created_at: '2026-11-03T12:00:00Z',
    },
  ],
  max_entries: 200,
  checking: true,
};

const ok = (code: string) =>
  HttpResponse.json({
    notice: { code, text: 'x', params: { cidr: '151.101.1.69' }, level: 'success' },
  });

describe('Domains → Advanced', () => {
  it('lists the allow-list and adds an entry', async () => {
    let posted: unknown = null;
    server.use(
      http.get('/api/v1/dns-pinning/expected', () => HttpResponse.json(LIST)),
      http.post('/api/v1/dns-pinning/expected', async ({ request }) => {
        posted = await request.json();
        return ok('dns_pinning.expected.added');
      }),
    );
    renderPage(<AdvancedPage />);
    const table = await screen.findByRole('table', {
      name: "Destinations that never use OptiGate's DNS",
    });
    expect(within(table).getByText('23.246.0.0/18')).toBeInTheDocument();
    expect(screen.getByText('2 of at most 200 entries.')).toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Add a destination' });
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Network or address' }),
      '151.101.1.69',
    );
    await userEvent.type(within(form).getByRole('textbox', { name: 'Note' }), 'Camera cloud');
    await userEvent.click(within(form).getByRole('button', { name: 'Add' }));
    await waitFor(() => {
      expect(posted).toEqual({ cidr: '151.101.1.69', note: 'Camera cloud' });
    });
    expect(await screen.findByText('151.101.1.69 is never refused now.')).toBeInTheDocument();
  });

  it('shows why an entry was refused on its field', async () => {
    server.use(
      http.get('/api/v1/dns-pinning/expected', () => HttpResponse.json(LIST)),
      http.post('/api/v1/dns-pinning/expected', () =>
        HttpResponse.json(
          {
            error: {
              code: 'dns_pinning.expected.overlaps',
              text: 'x',
              params: { other: '23.246.0.0/18' },
              field: 'cidr',
            },
          },
          { status: 409 },
        ),
      ),
    );
    renderPage(<AdvancedPage />);
    const form = await screen.findByRole('form', { name: 'Add a destination' });
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Network or address' }),
      '23.246.1.0/24',
    );
    await userEvent.click(within(form).getByRole('button', { name: 'Add' }));
    expect(
      await screen.findByText('That overlaps 23.246.0.0/18, already on the list.'),
    ).toBeInTheDocument();
  });

  it('removes an entry after asking', async () => {
    let removed: string | null = null;
    server.use(
      http.get('/api/v1/dns-pinning/expected', () => HttpResponse.json(LIST)),
      http.delete('/api/v1/dns-pinning/expected', ({ request }) => {
        removed = new URL(request.url).searchParams.get('cidr');
        return ok('dns_pinning.expected.removed');
      }),
    );
    renderPage(<AdvancedPage />);
    const table = await screen.findByRole('table', {
      name: "Destinations that never use OptiGate's DNS",
    });
    const row = within(table).getByRole('row', { name: /89\.106\.19\.0\/24/ });
    await userEvent.click(within(row).getByRole('button', { name: 'Remove' }));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove' }),
    );
    await waitFor(() => {
      expect(removed).toBe('89.106.19.0/24');
    });
  });
});
