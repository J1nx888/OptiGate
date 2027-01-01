import '@/i18n/kidsPages';

import Box from '@mui/material/Box';
import CssBaseline from '@mui/material/CssBaseline';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { theme } from '@/theme/theme';

import { WatchApp } from './WatchApp';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

const container = document.getElementById('root');
if (!container) {
  throw new Error('watch.html is missing the #root element');
}

createRoot(container).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        {/* The paper surface, not the page background: the theme's secondary
            text only meets WCAG AA contrast on it (axe, found by the plan's
            e2e dry-run; the admin SPA puts its text on cards). */}
        <Box sx={{ bgcolor: 'background.paper', minHeight: '100vh' }}>
          <WatchApp />
        </Box>
      </ThemeProvider>
    </QueryClientProvider>
  </StrictMode>,
);
