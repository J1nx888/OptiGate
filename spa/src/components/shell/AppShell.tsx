import Box from '@mui/material/Box';
import GlobalStyles from '@mui/material/GlobalStyles';
import { useTheme } from '@mui/material/styles';
import Toolbar from '@mui/material/Toolbar';
import useMediaQuery from '@mui/material/useMediaQuery';
import { useState } from 'react';
import { Outlet } from 'react-router';

import { BottomBar } from './BottomBar';
import { BOTTOM_BAR_HEIGHT } from './constants';
import { InterceptionOffBanner } from './InterceptionOffBanner';
import { SafetyFindingsBanner } from './SafetyFindingsBanner';
import { SideNav } from './SideNav';
import { TopBar } from './TopBar';
import { useRouteTitleKey } from './useRouteTitleKey';

export function AppShell() {
  const theme = useTheme();
  const desktop = useMediaQuery(theme.breakpoints.up('md'));
  const [mobileOpen, setMobileOpen] = useState(false);
  // Home lists everything that waits. Every other page keeps only what can't
  // wait: nothing being filtered, and safety alerts nobody opened yet, which
  // the Alerts page lists itself.
  const page = useRouteTitleKey();
  const listsAlerts = page === 'home' || page === 'alerts';
  const barHeight = desktop ? 0 : BOTTOM_BAR_HEIGHT;

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh' }}>
      {/* What sticks to the bottom of the screen sits above the bar (scrollClearance.ts). */}
      <GlobalStyles
        styles={{
          ':root': { '--og-bottom-bar': `${String(barHeight)}px`, scrollPaddingBottom: barHeight },
        }}
      />
      <TopBar />
      <SideNav
        variant={desktop ? 'permanent' : 'temporary'}
        open={desktop || mobileOpen}
        onClose={() => {
          setMobileOpen(false);
        }}
      />
      <Box component="main" sx={{ flexGrow: 1, minWidth: 0, p: { xs: 1.5, sm: 3 } }}>
        <Toolbar />
        <InterceptionOffBanner />
        {!listsAlerts && <SafetyFindingsBanner />}
        <Outlet />
        <Box sx={{ height: barHeight }} />
      </Box>
      {!desktop && (
        <BottomBar
          onMore={() => {
            setMobileOpen(true);
          }}
        />
      )}
    </Box>
  );
}
