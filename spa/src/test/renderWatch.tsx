import CssBaseline from '@mui/material/CssBaseline';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { ReactElement } from 'react';

import { theme } from '@/theme/theme';

import { makeTestQueryClient } from './renderWithProviders';

/** The Watch app's providers (no router, no admin session). */
export function renderWatch(element: ReactElement) {
  const queryClient = makeTestQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        {element}
      </ThemeProvider>
    </QueryClientProvider>,
  );
}
