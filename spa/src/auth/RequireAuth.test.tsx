import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { authKeys } from '@/api/endpoints/auth';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { useAuthStore } from './authStore';
import { RequireAuth } from './RequireAuth';

const session = {
  username: 'admin',
  csrf_token: 'csrf-123',
  expires_at: '2026-10-06T00:00:00Z',
  idle_timeout_seconds: 43200,
  remote: false,
  admin_phone: null,
};

const routes = [
  { element: <RequireAuth />, children: [{ path: '/', element: <p>Dashboard</p> }] },
  { path: '/login', element: <p>Sign in</p> },
];

const signedOut = () =>
  http.get('/api/v1/auth/session', () =>
    HttpResponse.json({ error: { code: 'auth.required', text: 'Sign in.' } }, { status: 401 }),
  );

describe('RequireAuth (internal #463)', () => {
  it('a 401 sends the admin to sign in', async () => {
    server.use(signedOut());
    renderWithRouter(routes, '/', { signedIn: false });
    expect(await screen.findByText('Sign in')).toBeInTheDocument();
  });

  it('signing in goes back to the part of the page the link named (internal #684)', async () => {
    server.use(signedOut());
    const { router } = renderWithRouter(routes, '/?q=1#apps', { signedIn: false });
    await screen.findByText('Sign in');
    expect(router.state.location.search).toBe(`?next=${encodeURIComponent('/?q=1#apps')}`);
  });

  it('a server error offers Retry and keeps the admin signed in', async () => {
    let calls = 0;
    server.use(
      http.get('/api/v1/auth/session', () => {
        calls++;
        return calls === 1
          ? HttpResponse.json(
              { error: { code: 'server.internal', text: 'Oops.' } },
              { status: 500 },
            )
          : HttpResponse.json(session);
      }),
    );
    renderWithRouter(routes, '/', { signedIn: false });
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Dashboard')).toBeInTheDocument();
    expect(screen.queryByText('Sign in')).not.toBeInTheDocument();
  });

  it('signing out drops the cached session, so it cannot sign the admin back in', async () => {
    const { queryClient } = renderWithRouter(routes, '/', { signedIn: false });
    expect(await screen.findByText('Dashboard')).toBeInTheDocument();
    useAuthStore.getState().markSignedOut();
    expect(await screen.findByText('Sign in')).toBeInTheDocument();
    await waitFor(() => {
      expect(queryClient.getQueryData(authKeys.session)).toBeUndefined();
    });
  });
});
