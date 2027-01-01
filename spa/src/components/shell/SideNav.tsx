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
import type { ReactElement } from 'react';
import { useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';
import { NAV_ITEMS, type NavGroup, type NavPage } from '@/navigation';
import { useUiStore } from '@/stores/uiStore';

import { DRAWER_COLLAPSED_WIDTH, DRAWER_WIDTH } from './constants';
import { NavLinkTarget } from './NavLinkTarget';
import { type HealthAlert, useHealthAlert, useRequestAlerts } from './navAlerts';
import { useNavLabel } from './useNavLabel';
import { useRouteTitleKey } from './useRouteTitleKey';

const ALERT_TEXT = { error: 'error.main', warning: 'warning.main' } as const;

/** What a "!" means, under the name it is on. */
const alertStyle = (alert: HealthAlert | null) => ({
  secondary: { color: ALERT_TEXT[alert?.color ?? 'warning'], noWrap: true },
});

interface SideNavProps {
  variant: 'permanent' | 'temporary';
  open: boolean;
  onClose: () => void;
}

export function SideNav({ variant, open, onClose }: SideNavProps) {
  const { t } = useTranslation('nav');
  const meta = useMetaQuery();
  const collapsed = useUiStore((s) => s.sidebarCollapsed) && variant === 'permanent';
  const toggleSidebar = useUiStore((s) => s.toggleSidebar);
  const openGroups = useUiStore((s) => s.openNavGroups);
  const setGroupOpen = useUiStore((s) => s.setNavGroupOpen);
  const width = collapsed ? DRAWER_COLLAPSED_WIDTH : DRAWER_WIDTH;
  // Red for anything Health says needs fixing, amber for what's worth a
  // look, so the admin sees it from any page.
  const healthAlert = useHealthAlert();
  const requests = useRequestAlerts();
  const current = useRouteTitleKey();
  const labelFor = useNavLabel();

  const badgeFor = (item: NavPage): number | string => {
    if (item.badge === 'home') return meta.data?.needs_parent ?? 0;
    if (item.badge === 'health') return healthAlert ? '!' : 0;
    if (item.badge === 'youtube') return meta.data?.youtube_pending_requests ? '!' : 0;
    if (item.badge === 'requests') return requests.byFolder[item.integration ?? ''] ? '!' : 0;
    return 0;
  };
  // What a group's "!" means, under its label in the same colour.
  const alertFor = (group: NavGroup): HealthAlert | null => {
    if (group.badge === 'requests' && requests.total) {
      return { color: 'warning', text: requests.texts.join('; ') };
    }
    return null;
  };
  const badgeColor = (item: NavPage) =>
    item.badge === 'health' ? (healthAlert?.color ?? 'error') : 'warning';

  // Unknown until the first answer arrives: say nothing, not "Off".
  const integrationState = (item: NavPage) =>
    item.integration ? meta.data?.integrations[item.integration] : undefined;

  /** Names a button that shows only its icon. */
  const iconTip = (label: string, button: ReactElement) =>
    collapsed ? (
      <Tooltip title={label} placement="right">
        {button}
      </Tooltip>
    ) : (
      button
    );

  const renderGroup = (group: NavGroup) => {
    const active = group.children.some((page) => page.key === current);
    const isOpen = openGroups[group.group] ?? (active || Boolean(group.startsOpen));
    const alert = alertFor(group);
    const label = t(`groups.${group.group}`);
    // Icons alone have no room for a group's pages, so opening one there
    // widens the sidebar first.
    const toggle = () => {
      if (collapsed) toggleSidebar();
      setGroupOpen(group.group, collapsed || !isOpen);
    };
    const button = (
      <ListItemButton
        selected={active}
        aria-expanded={isOpen && !collapsed}
        aria-label={collapsed ? label : undefined}
        onClick={toggle}
      >
        <ListItemIcon sx={{ minWidth: 36 }}>
          {/* A group keeps its badge when closed. */}
          <Badge color={alert?.color} badgeContent={alert && '!'}>
            <FontAwesomeIcon icon={group.icon} />
          </Badge>
        </ListItemIcon>
        {!collapsed && (
          <ListItemText primary={label} secondary={alert?.text} slotProps={alertStyle(alert)} />
        )}
        {!collapsed && <FontAwesomeIcon icon={isOpen ? faChevronDown : faChevronRight} size="xs" />}
      </ListItemButton>
    );
    return (
      <li key={group.group}>
        {iconTip(label, button)}
        <Collapse in={isOpen && !collapsed} unmountOnExit>
          <List disablePadding>{group.children.map((page) => renderPage(page, true))}</List>
        </Collapse>
      </li>
    );
  };

  const renderPage = (item: NavPage, nested = false) => {
    const label = labelFor(item.key);
    const badge = badgeFor(item);
    const alert = item.badge === 'health' ? healthAlert : null;
    const button = (
      <ListItemButton
        component={NavLinkTarget}
        item={item}
        selected={item.key === current}
        // With a `to`, ButtonBase treats this as a link (no role="button"),
        // so screen readers announce navigation links as links.
        to={item.to}
        sx={{
          pl: nested ? 7 : 2,
          '&.Mui-selected': { bgcolor: 'action.selected', fontWeight: 600 },
        }}
        onClick={variant === 'temporary' ? onClose : undefined}
      >
        {item.icon && (
          <ListItemIcon sx={{ minWidth: 36 }}>
            <Badge color={badgeColor(item)} badgeContent={badge} invisible={!badge}>
              <FontAwesomeIcon icon={item.icon} />
            </Badge>
          </ListItemIcon>
        )}
        {!collapsed && (
          <ListItemText primary={label} secondary={alert?.text} slotProps={alertStyle(alert)} />
        )}
        {/* An integration says whether it is switched on. Weight, not a
            colour, tells On from Off: green on the selected row's
            background fails the contrast check, and so does grey caption
            text on a hovered row. */}
        {!collapsed && integrationState(item) !== undefined && (
          <Typography
            variant="caption"
            sx={{ mr: 1, color: 'text.primary', fontWeight: integrationState(item) ? 700 : 400 }}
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
    return <li key={item.key}>{iconTip(label, button)}</li>;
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
        <List component="ul">
          {NAV_ITEMS.map((item) => ('children' in item ? renderGroup(item) : renderPage(item)))}
        </List>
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
