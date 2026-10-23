import type { ComponentType } from 'react';
import { createBrowserRouter, Navigate, type RouteObject } from 'react-router';

import { LoginPage } from './auth/LoginPage';
import { RequireAuth } from './auth/RequireAuth';
import { AppShell } from './components/shell/AppShell';
import type { NavKey } from './navigation';
import { NotFoundPage } from './pages/NotFoundPage';
import { RouteErrorPage } from './pages/RouteErrorPage';

/** A NavKey doubles as the page-title key in the `nav` namespace, so the
 *  compiler checks every route title exists in nav.json. */
export interface RouteHandle {
  titleKey: NavKey;
}

/** A ported page, lazy-loaded: one chunk per area, so the first load only
 *  fetches the shell (the internal planning notes §4). `name` is the module's export. */
function page(
  path: string,
  titleKey: NavKey,
  loader: () => Promise<Record<string, unknown>>,
  name: string,
): RouteObject {
  const handle: RouteHandle = { titleKey };
  return {
    path,
    handle,
    lazy: async () => {
      const module = await loader();
      const component = module[name];
      if (typeof component !== 'function') {
        throw new Error(`Page module has no export named ${name}`);
      }
      return { Component: component as ComponentType };
    },
  };
}

/** The Settings sub-pages: path, title key, export name. */
const SETTINGS_PAGES = [
  ['general', 'settings_general', 'SettingsGeneralPage'],
  ['security', 'settings_security', 'SettingsSecurityPage'],
  ['filtering', 'settings_filtering', 'SettingsFilteringPage'],
  ['network', 'settings_network', 'SettingsNetworkPage'],
  ['troubleshooting', 'settings_troubleshooting', 'SettingsTroubleshootingPage'],
  ['devices', 'settings_devices', 'SettingsDevicesPage'],
  ['backup', 'settings_backup', 'SettingsBackupPage'],
] as const;

export const router = createBrowserRouter(
  [
    { path: '/login', element: <LoginPage /> },
    {
      element: <RequireAuth />,
      errorElement: <RouteErrorPage />,
      children: [
        {
          element: <AppShell />,
          children: [
            { index: true, element: <Navigate to="/report" replace /> },
            page('report', 'report', () => import('./pages/report/ReportPage'), 'ReportPage'),
            page('users', 'users', () => import('./pages/users/UsersPage'), 'UsersPage'),
            page(
              'users/:userId',
              'users',
              () => import('./pages/users/UserDetailPage'),
              'UserDetailPage',
            ),
            page('domains', 'domains', () => import('./pages/domains/DomainsPage'), 'DomainsPage'),
            page(
              'domains/:domainId',
              'domains',
              () => import('./pages/domains/DomainDetailPage'),
              'DomainDetailPage',
            ),
            page(
              'allowlist/:allowlistId',
              'domains',
              () => import('./pages/domains/AllowlistPages'),
              'AllowlistEntryPage',
            ),
            page(
              'allowlist-groups/:groupId',
              'domains',
              () => import('./pages/domains/AllowlistPages'),
              'AllowlistGroupPage',
            ),
            page(
              'categories',
              'categories',
              () => import('./pages/categories/CategoriesPage'),
              'CategoriesPage',
            ),
            page(
              'categories/:categoryId',
              'categories',
              () => import('./pages/categories/CategoryDetailPage'),
              'CategoryDetailPage',
            ),
            page(
              'schedules',
              'schedules',
              () => import('./pages/schedules/SchedulesPage'),
              'SchedulesPage',
            ),
            page(
              'schedules/:scheduleId',
              'schedules',
              () => import('./pages/schedules/ScheduleDetailPage'),
              'ScheduleDetailPage',
            ),
            page('devices', 'devices', () => import('./pages/devices/DevicesPage'), 'DevicesPage'),
            page(
              'devices/:deviceId',
              'devices',
              () => import('./pages/devices/DeviceDetailPage'),
              'DeviceDetailPage',
            ),
            page(
              'groups/:groupId',
              'devices',
              () => import('./pages/devices/GroupDetailPage'),
              'GroupDetailPage',
            ),
            { path: 'integrations', element: <Navigate to="/integrations/crunchyroll" replace /> },
            page(
              'integrations/crunchyroll',
              'crunchyroll',
              () => import('./pages/integrations/CrunchyrollPage'),
              'CrunchyrollPage',
            ),
            page(
              'integrations/youtube',
              'youtube',
              () => import('./pages/integrations/youtube/YouTubePage'),
              'YouTubePage',
            ),
            page(
              'integrations/youtube/api-key',
              'youtube',
              () => import('./pages/integrations/youtube/YouTubeKeyHelpPage'),
              'YouTubeKeyHelpPage',
            ),
            { path: 'health', element: <Navigate to="/health/overview" replace /> },
            page(
              'health/overview',
              'health_overview',
              () => import('./pages/health/HealthPages'),
              'HealthOverviewPage',
            ),
            page(
              'health/interception',
              'health_interception',
              () => import('./pages/health/HealthPages'),
              'HealthInterceptionPage',
            ),
            page(
              'health/host',
              'health_host',
              () => import('./pages/health/HealthPages'),
              'HealthHostPage',
            ),
            page(
              'health/events',
              'events',
              () => import('./pages/events/EventsPage'),
              'EventsPage',
            ),
            // Old links and bookmarks (Events was top-level until 2026-10-02).
            { path: 'events', element: <Navigate to="/health/events" replace /> },
            { path: 'settings', element: <Navigate to="/settings/general" replace /> },
            ...SETTINGS_PAGES.map(([path, titleKey, name]) =>
              page(
                `settings/${path}`,
                titleKey,
                () => import('./pages/settings/SettingsPages'),
                name,
              ),
            ),
            { path: '*', element: <NotFoundPage /> },
          ],
        },
      ],
    },
  ],
  { basename: '/app' },
);
