import CssBaseline from '@mui/material/CssBaseline';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from 'react-router/dom';

import { queryClient } from './api/queryClient';
import { ConfirmDialog } from './components/ConfirmDialog';
import { Notifier } from './components/Notifier';
import { router } from './router';
import { theme } from './theme/theme';

/** Notifier and ConfirmDialog sit outside the router, so a notice pushed
 *  just before a redirect to /login is still shown on the login page. */
export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline enableColorScheme />
        <RouterProvider router={router} />
        <Notifier />
        <ConfirmDialog />
      </ThemeProvider>
    </QueryClientProvider>
  );
}
