import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { BackLink } from './BackLink';

describe('BackLink', () => {
  it('?from=user:3 shows "Back to child Alex" before the list link', async () => {
    let asked: string | null = null;
    server.use(
      http.get('/api/v1/lookups/origin', ({ request }) => {
        asked = new URL(request.url).searchParams.get('from');
        return HttpResponse.json({ kind: 'user', id: 3, name: 'Alex' });
      }),
    );
    renderPage(<BackLink listPath="/devices" listLabel="All devices" />, {
      path: '/devices/7?from=user:3',
      pattern: '/devices/:deviceId',
    });
    const back = await screen.findByRole('link', { name: '← Back to child Alex' });
    expect(back).toHaveAttribute('href', '/users/3');
    expect(screen.getByRole('link', { name: '← All devices' })).toHaveAttribute('href', '/devices');
    expect(asked).toBe('user:3');
  });

  it('an invalid or unknown origin shows only the list link', async () => {
    renderPage(<BackLink listPath="/devices" listLabel="All devices" />, {
      path: '/devices/7?from=javascript:alert(1)',
      pattern: '/devices/:deviceId',
    });
    expect(await screen.findByRole('link', { name: '← All devices' })).toBeInTheDocument();
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('a link back to the same page is not shown', async () => {
    server.use(
      http.get('/api/v1/lookups/origin', () =>
        HttpResponse.json({ kind: 'device', id: 7, name: 'Kitchen TV' }),
      ),
    );
    renderPage(<BackLink listPath="/devices" listLabel="All devices" />, {
      path: '/devices/7?from=device:7',
      pattern: '/devices/:deviceId',
    });
    await screen.findByRole('link', { name: '← All devices' });
    expect(screen.queryByText(/Back to device/)).not.toBeInTheDocument();
  });
});
