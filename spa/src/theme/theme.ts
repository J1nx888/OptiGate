import { createTheme } from '@mui/material/styles';

// Same tokens as dashboard/static/css/app.css (light and dark), except the
// light primary: app.css's #2f6fed is 4.17:1 on the #f3f5fa page background,
// under WCAG AA's 4.5:1 for normal text (axe, the internal planning notes). #2563eb is the
// same hue, a shade deeper: 4.74:1 there, 5.17:1 for white text on it.
export const theme = createTheme({
  // A data attribute (not only the media query) so Settings → Appearance
  // can force light or dark per browser (D19-4); "system" still follows
  // the device.
  cssVariables: { colorSchemeSelector: 'data' },
  colorSchemes: {
    light: {
      palette: {
        primary: { main: '#2563eb', dark: '#1d4ed8', contrastText: '#ffffff' },
        success: { main: '#15803d' },
        error: { main: '#b91c1c' },
        warning: { main: '#b45309' },
        background: { default: '#f3f5fa', paper: '#ffffff' },
        text: { primary: '#1e293b', secondary: '#64748b' },
        divider: '#e2e8f0',
      },
    },
    dark: {
      palette: {
        primary: { main: '#6693f5', dark: '#8fb0f8', contrastText: '#0b1120' },
        success: { main: '#4ade80' },
        error: { main: '#f87171' },
        warning: { main: '#fbbf24' },
        background: { default: '#0f172a', paper: '#1a2438' },
        text: { primary: '#e5eaf3', secondary: '#94a3b8' },
        divider: '#2c3a52',
      },
    },
  },
  shape: { borderRadius: 12 },
  typography: {
    fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
    button: { textTransform: 'none', fontWeight: 600 },
  },
  components: {
    // A device set to reduce motion gets no sliding or fading: sections,
    // menus, dialogs and toasts are simply there. The e2e suite runs this
    // way too (spa/playwright.config.ts): a tap on a button inside a section
    // that was still sliding open could miss it (internal #161).
    MuiCssBaseline: {
      styleOverrides: {
        '@media (prefers-reduced-motion: reduce)': {
          '*, *::before, *::after': {
            transitionDuration: '0.01ms !important',
            transitionDelay: '0s !important',
          },
        },
      },
    },
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiCard: { defaultProps: { variant: 'outlined' } },
    MuiTextField: { defaultProps: { size: 'small' } },
  },
});
