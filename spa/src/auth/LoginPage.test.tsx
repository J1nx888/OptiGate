import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { LoginPage } from './LoginPage';

// The /users route is a stand-in, so the test doesn't depend on the real page.
const routes = [
  { path: '/login', element: <LoginPage /> },
  { path: '/users', element: <h1>Users stand-in</h1> },
  { path: '/home', element: <h1>Home stand-in</h1> },
];

describe('LoginPage', () => {
  it('signs in and continues to the page from ?next=', async () => {
    let sent: unknown;
    server.use(
      http.post('/api/v1/auth/login', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          username: 'admin',
          csrf_token: 't',
          expires_at: '2026-10-06T00:00:00Z',
          idle_timeout_seconds: 43200,
          remote: false,
          admin_phone: null,
        });
      }),
    );
    renderWithRouter(routes, '/login?next=%2Fusers', { signedIn: false });
    await userEvent.type(screen.getByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { name: 'Users stand-in' })).toBeInTheDocument();
    expect(sent).toEqual({ username: 'admin', password: 'secret' });
  });

  it('never follows ?next= off the site', async () => {
    server.use(
      http.post('/api/v1/auth/login', () =>
        HttpResponse.json({
          username: 'admin',
          csrf_token: 't',
          expires_at: '2026-10-06T00:00:00Z',
          idle_timeout_seconds: 43200,
          remote: false,
          admin_phone: null,
        }),
      ),
    );
    renderWithRouter(routes, '/login?next=%2F%2Fevil.example', { signedIn: false });
    await userEvent.type(screen.getByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { name: 'Home stand-in' })).toBeInTheDocument();
  });

  it('shows the translated server message for wrong credentials', async () => {
    server.use(
      http.post('/api/v1/auth/login', () =>
        HttpResponse.json(
          { error: { code: 'auth.invalid_credentials', text: 'x', params: {} } },
          { status: 401 },
        ),
      ),
    );
    renderWithRouter(routes, '/login', { signedIn: false });
    await userEvent.type(screen.getByLabelText('Username'), 'admin');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText("That username or password isn't right.")).toBeInTheDocument();
  });

  it('requires both fields before calling the server', async () => {
    renderWithRouter(routes, '/login', { signedIn: false });
    expect(document.title).toBe('Sign in to OptiGate');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    // No handler for POST /auth/login: a request would fail the test
    // (onUnhandledRequest: 'error').
    expect(await screen.findAllByText('Required')).toHaveLength(2);
  });
});
