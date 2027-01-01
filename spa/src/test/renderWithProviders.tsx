import CssBaseline from '@mui/material/CssBaseline';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { ReactElement } from 'react';
import { createMemoryRouter, type RouteObject } from 'react-router';
import { RouterProvider } from 'react-router/dom';

import { mutationDefaults } from '@/api/queryClient';
import { useAuthStore } from '@/auth/authStore';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Notifier } from '@/components/Notifier';
import { theme } from '@/theme/theme';

import { session } from './msw/handlers';

export function makeTestQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 0 }, mutations: mutationDefaults },
  });
}

/** Render routes in a memory router, with every provider the app has. */
export function renderWithRouter(
  routes: RouteObject[],
  initialEntry = '/',
  { signedIn = true } = {},
) {
  if (signedIn) useAuthStore.getState().setSession(session);
  const queryClient = makeTestQueryClient();
  const router = createMemoryRouter(routes, { initialEntries: [initialEntry] });
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <RouterProvider router={router} />
        <Notifier />
        <ConfirmDialog />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return { ...utils, router, queryClient };
}

/** Render one page component at a path (params come from `pattern`). */
export function renderPage(
  element: ReactElement,
  { path = '/', pattern }: { path?: string; pattern?: string } = {},
) {
  return renderWithRouter([{ path: pattern ?? path, element }], path);
}
