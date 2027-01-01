import { screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { AppShell } from './AppShell';

const FINDINGS = "2 new safety alerts on Alex's phone.";

describe('AppShell', () => {
  beforeEach(() => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          needs_parent: 3,
          update_available: '9.9.9',
          safety_findings: [{ device_id: 4, label: "Alex's phone", user_id: 5, new: 2 }],
        }),
      ),
    );
  });

  const show = (titleKey: 'home' | 'alerts' | 'users') =>
    renderWithRouter([
      {
        element: <AppShell />,
        children: [{ path: '/', element: <p>The page</p>, handle: { titleKey } }],
      },
    ]);

  it('says on every other page only what cannot wait', async () => {
    show('users');
    expect(await screen.findByText(FINDINGS)).toBeInTheDocument();
    expect(screen.queryByText(/9\.9\.9/)).not.toBeInTheDocument();
  });

  it.each(['home', 'alerts'] as const)('leaves the safety alerts to %s itself', async (page) => {
    show(page);
    await waitFor(() => {
      expect(screen.getByRole('link', { name: /Home/ })).toHaveTextContent('3');
    });
    expect(screen.queryByText(FINDINGS)).not.toBeInTheDocument();
  });
});
