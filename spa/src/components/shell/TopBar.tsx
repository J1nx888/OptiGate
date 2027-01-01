import { faRightFromBracket } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import AppBar from '@mui/material/AppBar';
import Box from '@mui/material/Box';
import Chip from '@mui/material/Chip';
import IconButton from '@mui/material/IconButton';
import Toolbar from '@mui/material/Toolbar';
import Tooltip from '@mui/material/Tooltip';
import Typography from '@mui/material/Typography';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import { useLogoutMutation } from '@/api/endpoints/auth';
import { useAuthStore } from '@/auth/authStore';
import { useRemote } from '@/auth/useRemote';
import { BrandMark } from '@/components/BrandMark';

import { useNavLabel } from './useNavLabel';
import { useRouteTitleKey } from './useRouteTitleKey';

export function TopBar() {
  const { t } = useTranslation(['common', 'auth']);
  const titleKey = useRouteTitleKey();
  const labelFor = useNavLabel();
  const title = titleKey ? labelFor(titleKey) : t('common:app.name');
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const logout = useLogoutMutation();
  const remote = useRemote();
  const adminPhone = useAuthStore((s) => s.adminPhone);

  useEffect(() => {
    // A page without a title key (e.g. Not found) shows just the app name.
    document.title = titleKey ? `${title} · ${t('common:app.name')}` : title;
  }, [titleKey, title, t]);

  const onSignOut = async () => {
    // Signed out locally even if the server call failed (e.g. network), so
    // that failure is dropped rather than left unhandled (internal #463). Every
    // cached admin record leaves memory.
    await logout.mutateAsync().catch(() => undefined);
    queryClient.clear();
    useAuthStore.getState().markSignedOut();
    await navigate('/login', { replace: true });
  };

  return (
    <AppBar
      position="fixed"
      elevation={0}
      color="default"
      sx={{ zIndex: (th) => th.zIndex.drawer + 1 }}
    >
      <Toolbar>
        <Box sx={{ mr: 1.5 }}>
          <BrandMark size={32} />
        </Box>
        <Typography variant="h6" component="span" sx={{ flexGrow: 1 }} noWrap>
          {title}
        </Typography>
        {remote && (
          // Signed in from an admin phone away from home (internal #247).
          <Tooltip title={t('auth:remote.badge_hint', { phone: adminPhone ?? '' })}>
            <Chip
              label={t('auth:remote.badge')}
              color="info"
              size="small"
              variant="outlined"
              tabIndex={0}
              sx={{ mr: 1 }}
            />
          </Tooltip>
        )}
        <Tooltip title={t('auth:sign_out')}>
          <IconButton onClick={onSignOut} aria-label={t('auth:sign_out')}>
            <FontAwesomeIcon icon={faRightFromBracket} />
          </IconButton>
        </Tooltip>
      </Toolbar>
    </AppBar>
  );
}
