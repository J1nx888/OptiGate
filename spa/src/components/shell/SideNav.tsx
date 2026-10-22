import {
  faAnglesLeft,
  faAnglesRight,
  faChevronDown,
  faChevronRight,
} from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Badge from '@mui/material/Badge';
import Collapse from '@mui/material/Collapse';
import Drawer from '@mui/material/Drawer';
import List from '@mui/material/List';
import ListItemButton from '@mui/material/ListItemButton';
import ListItemIcon from '@mui/material/ListItemIcon';
import ListItemText from '@mui/material/ListItemText';
import Toolbar from '@mui/material/Toolbar';
import Tooltip from '@mui/material/Tooltip';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { NAV_ITEMS, type NavItem } from '@/navigation';
import { useUiStore } from '@/stores/uiStore';

import { DRAWER_COLLAPSED_WIDTH, DRAWER_WIDTH } from './constants';
import { NavLinkTarget } from './NavLinkTarget';
import { useHealthAlert } from './useHealthAlert';

const ALERT_TEXT = { error: 'error.main', warning: 'warning.main' } as const;

interface SideNavProps {
  variant: 'permanent' | 'temporary';
  open: boolean;
  onClose: () => void;
}

export function SideNav({ variant, open, onClose }: SideNavProps) {
  const { t } = useTranslation('nav');
  const { pathname } = useLocation();
  const meta = useMetaQuery();
  const collapsed = useUiStore((s) => s.sidebarCollapsed) && variant === 'permanent';
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);
  const openGroups = useUiStore((s) => s.openNavGroups);
  const setGroupOpen = useUiStore((s) => s.setNavGroupOpen);
  const width = collapsed ? DRAWER_COLLAPSED_WIDTH : DRAWER_WIDTH;
  // Red for anything Health → Overview says needs fixing, amber for what's
  // worth a look, so the admin sees it from any page.
  const healthAlert = useHealthAlert();
  // Kids' YouTube requests waiting for a parent: the same "!" on
  // Integrations and on its YouTube page.
  const youtubeRequests = meta.data?.youtube_pending_requests ?? 0;

  const badgeFor = (item: NavItem): number | string => {
    if (item.badge === 'pending') return meta.data?.pending_approval_count ?? 0;
    if (item.badge === 'health') return healthAlert ? '!' : 0;
    if (item.badge === 'youtube') return youtubeRequests ? '!' : 0;
    return 0;
  };
  const badgeColor = (item: NavItem) =>
    item.badge === 'health' ? (healthAlert?.color ?? 'error') : 'warning';
  // Under the group's label, in the alert's colour: what the "!" means.
  const secondaryFor = (item: NavItem) => {
    if (!item.children) return undefined;
    if (item.badge === 'health' && healthAlert) return healthAlert.text;
    if (item.badge === 'youtube' && youtubeRequests)
      return t('youtube_alert', { count: youtubeRequests });
    return undefined;
  };
  const secondaryColor = (item: NavItem) =>
    item.badge === 'health' ? ALERT_TEXT[healthAlert?.color ?? 'error'] : ALERT_TEXT.warning;

  // Unknown until the first answer arrives: say nothing, not "Off".
  const integrationState = (item: NavItem) =>
    item.integration ? meta.data?.integrations[item.integration] : undefined;

  const renderItem = (item: NavItem, depth = 0) => {
    const label = t(item.key);
    const badge = badgeFor(item);
    if (item.children) {
      const active = pathname.startsWith(item.to);
      const isOpen = openGroups[item.key] ?? active;
      return (
        <li key={item.key}>
          <ListItemButton
            selected={active}
            aria-expanded={isOpen}
            onClick={() => {
              setGroupOpen(item.key, !isOpen);
            }}
          >
            {item.icon && (
              <ListItemIcon sx={{ minWidth: 36 }}>
                {/* A group keeps its badge (the Health alarm) when closed. */}
                <Badge color={badgeColor(item)} badgeContent={badge} invisible={!badge}>
                  <FontAwesomeIcon icon={item.icon} />
                </Badge>
              </ListItemIcon>
            )}
            {!collapsed && (
              <ListItemText
                primary={label}
                secondary={secondaryFor(item)}
                slotProps={{
                  secondary: { color: secondaryColor(item), noWrap: true },
                }}
              />
            )}
            {!collapsed && (
              <FontAwesomeIcon icon={isOpen ? faChevronDown : faChevronRight} size="xs" />
            )}
          </ListItemButton>
          <Collapse in={isOpen && !collapsed} unmountOnExit>
            <List disablePadding>{item.children.map((child) => renderItem(child, depth + 1))}</List>
          </Collapse>
        </li>
      );
    }
    const button = (
      <ListItemButton
        component={NavLinkTarget}
        item={item}
        // With a `to`, ButtonBase treats this as a link (no role="button"),
        // so screen readers announce navigation links as links.
        to={item.to}
        // NavLink adds the `active` class on the current page (legacy
        // sidebar-item.active).
        sx={{ pl: depth ? 7 : 2, '&.active': { bgcolor: 'action.selected', fontWeight: 600 } }}
        onClick={variant === 'temporary' ? onClose : undefined}
      >
        {item.icon && (
          <ListItemIcon sx={{ minWidth: 36 }}>
            <Badge color={badgeColor(item)} badgeContent={badge} invisible={!badge}>
              <FontAwesomeIcon icon={item.icon} />
            </Badge>
          </ListItemIcon>
        )}
        {!collapsed && <ListItemText primary={label} />}
        {/* An integration says whether it is switched on. Weight, not a
            colour, tells On from Off: green on the selected row's
            background fails the contrast check. */}
        {!collapsed && integrationState(item) !== undefined && (
          <Typography
            variant="caption"
            sx={{
              mr: 1,
              color: integrationState(item) ? 'text.primary' : 'text.secondary',
              fontWeight: integrationState(item) ? 700 : 400,
            }}
          >
            {t(integrationState(item) ? 'integration_on' : 'integration_off')}
          </Typography>
        )}
        {/* A sub-page has no icon to carry the mark, so it sits after the label. */}
        {!item.icon && !collapsed && Boolean(badge) && (
          <Badge color={badgeColor(item)} badgeContent={badge} sx={{ mr: 1.5 }} />
        )}
      </ListItemButton>
    );
    return (
      <li key={item.key}>
        {collapsed ? (
          <Tooltip title={label} placement="right">
            {button}
          </Tooltip>
        ) : (
          button
        )}
      </li>
    );
  };

  return (
    <Drawer
      variant={variant}
      open={open}
      onClose={onClose}
      sx={{
        width,
        flexShrink: 0,
        '& .MuiDrawer-paper': { width, boxSizing: 'border-box', overflowX: 'hidden' },
      }}
    >
      <Toolbar />
      <nav aria-label={t('main_navigation')}>
        <List component="ul">{NAV_ITEMS.map((item) => renderItem(item))}</List>
      </nav>
      {/* Loose controls, not a list: a <ul> may only contain <li> (axe `list`). */}
      <List component="div" sx={{ mt: 'auto' }}>
        {variant === 'permanent' && (
          <ListItemButton onClick={toggleSidebar} aria-label={t('toggle_sidebar')}>
            <ListItemIcon sx={{ minWidth: 36 }}>
              <FontAwesomeIcon icon={collapsed ? faAnglesRight : faAnglesLeft} />
            </ListItemIcon>
            {!collapsed && <ListItemText primary={t('collapse')} />}
          </ListItemButton>
        )}
      </List>
    </Drawer>
  );
}
