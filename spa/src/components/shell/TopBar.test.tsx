import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { useAuthStore } from '@/auth/authStore';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { TopBar } from './TopBar';

describe('TopBar', () => {
  // Vitest fails the run on an unhandled rejection, which the failed
  // logout call used to leave (internal #463).
  it('signs out locally when the server call fails', async () => {
    server.use(http.post('/api/v1/auth/logout', () => HttpResponse.json({}, { status: 500 })));
    renderWithRouter([
      { path: '/', element: <TopBar /> },
      { path: '/login', element: <p>login page</p> },
    ]);

    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));

    expect(await screen.findByText('login page')).toBeInTheDocument();
    expect(useAuthStore.getState().status).toBe('signed_out');
  });
});
