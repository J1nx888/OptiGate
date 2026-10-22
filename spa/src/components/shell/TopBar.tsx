import { faBars, faRightFromBracket } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import AppBar from '@mui/material/AppBar';
import Badge from '@mui/material/Badge';
import Box from '@mui/material/Box';
import IconButton from '@mui/material/IconButton';
import Toolbar from '@mui/material/Toolbar';
import Tooltip from '@mui/material/Tooltip';
import Typography from '@mui/material/Typography';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useMatches, useNavigate } from 'react-router';

import { useLogoutMutation } from '@/api/endpoints/auth';
import { useAuthStore } from '@/auth/authStore';
import type { RouteHandle } from '@/router';
import { BrandMark } from '@/components/BrandMark';

import { useMenuAlert } from './useHealthAlert';

interface TopBarProps {
  showMenuButton: boolean;
  onMenuClick: () => void;
}

function useRouteTitleKey(): RouteHandle['titleKey'] | undefined {
  const matches = useMatches();
  for (let i = matches.length - 1; i >= 0; i--) {
    const handle = matches[i]?.handle as RouteHandle | undefined;
    if (handle?.titleKey) return handle.titleKey;
  }
  return undefined;
}

export function TopBar({ showMenuButton, onMenuClick }: TopBarProps) {
  const { t } = useTranslation(['nav', 'common', 'auth']);
  const titleKey = useRouteTitleKey();
  const menuAlert = useMenuAlert();
  // A sub-page's title names its section too ("Settings · Network").
  const title = titleKey
    ? t(`nav:titles.${titleKey}`, { defaultValue: t(`nav:${titleKey}`) })
    : t('common:app.name');
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const logout = useLogoutMutation();

  useEffect(() => {
    // A page without a title key (e.g. Not found) shows just the app name.
    document.title = titleKey ? `${title} · ${t('common:app.name')}` : title;
  }, [titleKey, title, t]);

  const onSignOut = async () => {
    try {
      await logout.mutateAsync();
    } finally {
      // Signed out locally even if the server call failed (e.g. network):
      // drop every cached admin record from memory.
      queryClient.clear();
      useAuthStore.getState().markSignedOut();
      await navigate('/login', { replace: true });
    }
  };

  return (
    <AppBar
      position="fixed"
      elevation={0}
      color="default"
      sx={{ zIndex: (th) => th.zIndex.drawer + 1 }}
    >
      <Toolbar>
        {showMenuButton && (
          <IconButton
            edge="start"
            onClick={onMenuClick}
            aria-label={
              menuAlert ? `${t('nav:open_menu')} (${menuAlert.text})` : t('nav:open_menu')
            }
            sx={{ mr: 1 }}
          >
            {/* On a phone the sidebar is hidden, so its alerts show here. */}
            <Badge color={menuAlert?.color ?? 'error'} badgeContent="!" invisible={!menuAlert}>
              <FontAwesomeIcon icon={faBars} />
            </Badge>
          </IconButton>
        )}
        <Box sx={{ mr: 1.5 }}>
          <BrandMark size={32} />
        </Box>
        <Typography variant="h6" component="span" sx={{ flexGrow: 1 }} noWrap>
          {title}
        </Typography>
        <Tooltip title={t('auth:sign_out')}>
          <IconButton onClick={onSignOut} aria-label={t('auth:sign_out')}>
            <FontAwesomeIcon icon={faRightFromBracket} />
          </IconButton>
        </Tooltip>
      </Toolbar>
    </AppBar>
  );
}
