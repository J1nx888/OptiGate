import '@/i18n/kidsPages';

import Box from '@mui/material/Box';
import CssBaseline from '@mui/material/CssBaseline';
import { ThemeProvider } from '@mui/material/styles';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { theme } from '@/theme/theme';

import { KidsApp } from './KidsApp';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1 } },
});

const container = document.getElementById('root');
if (!container) {
  throw new Error('kids.html is missing the #root element');
}

createRoot(container).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        {/* The paper surface, as in the Watch app: the theme's secondary
            text only meets WCAG AA contrast on it. */}
        <Box sx={{ bgcolor: 'background.paper', minHeight: '100vh' }}>
          <KidsApp />
        </Box>
      </ThemeProvider>
    </QueryClientProvider>
  </StrictMode>,
);
