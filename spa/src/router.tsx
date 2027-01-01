import type { ComponentType } from 'react';
import { createBrowserRouter, Navigate, type RouteObject } from 'react-router';

import { LoginPage } from './auth/LoginPage';
import { RequireAuth } from './auth/RequireAuth';
import { AppShell } from './components/shell/AppShell';
import { ADMIN_FOLDERS } from './integrations/admin';
import type { NavTitleKey } from './navigation';
import { loadPageFiles } from './pageFiles';
import { NotFoundPage } from './pages/NotFoundPage';
import { RouteErrorPage } from './pages/RouteErrorPage';
import { RulesRedirect } from './pages/rules/RulesRedirect';
import { OLD_SYSTEM_ADDRESSES } from './pages/system/oldAddresses';

/** A NavKey doubles as the page-title key in the `nav` namespace, so the
 *  compiler checks every route title exists in nav.json. An integration
 *  folder's pages are titled from its own text instead (FolderNavKey). */
export interface RouteHandle {
  titleKey: NavTitleKey;
}

/** A ported page, lazy-loaded: one chunk per area, so the first load only
 *  fetches the shell (the internal planning notes §4). `name` is the module's export. */
function page(
  path: string,
  titleKey: NavTitleKey,
  loader: () => Promise<Record<string, unknown>>,
  name: string,
): RouteObject {
  const handle: RouteHandle = { titleKey };
  return {
    path,
    handle,
    lazy: async () => {
      const module = await loadPageFiles(loader);
      const component = module[name];
      if (typeof component !== 'function') {
        throw new Error(`Page module has no export named ${name}`);
      }
      return { Component: component as ComponentType };
    },
  };
}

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
            { index: true, element: <Navigate to="/home" replace /> },
            page('home', 'home', () => import('./pages/home/HomePage'), 'HomePage'),
            page('report', 'report', () => import('./pages/report/ActivityPage'), 'ActivityPage'),
            page('alerts', 'alerts', () => import('./pages/alerts/AlertsPage'), 'AlertsPage'),
            page('users', 'users', () => import('./pages/users/UsersPage'), 'UsersPage'),
            page(
              'users/:userId',
              'users',
              () => import('./pages/users/UserDetailPage'),
              'UserDetailPage',
            ),
            page('rules', 'rules', () => import('./pages/rules/RulesPage'), 'RulesPage'),
            // What became its tabs: bookmarks, alerts and links from other pages.
            { path: 'schedules', element: <RulesRedirect tab="schedules" /> },
            { path: 'categories', element: <RulesRedirect tab="categories" /> },
            { path: 'domains', element: <RulesRedirect tab="sites" /> },
            { path: 'settings/filtering', element: <RulesRedirect tab="filters" /> },
            page(
              'domains/advanced',
              'rules',
              () => import('./pages/domains/AdvancedPage'),
              'AdvancedPage',
            ),
            page(
              'domains/:domainId',
              'rules',
              () => import('./pages/domains/DomainDetailPage'),
              'DomainDetailPage',
            ),
            page(
              'allowlist/:allowlistId',
              'rules',
              () => import('./pages/domains/AllowlistPages'),
              'AllowlistEntryPage',
            ),
            page(
              'allowlist-groups/:groupId',
              'rules',
              () => import('./pages/domains/AllowlistPages'),
              'AllowlistGroupPage',
            ),
            page(
              'categories/:categoryId',
              'rules',
              () => import('./pages/categories/CategoryDetailPage'),
              'CategoryDetailPage',
            ),
            page(
              'schedules/holidays/:holidayId',
              'rules',
              () => import('./pages/schedules/HolidayDetailPage'),
              'HolidayDetailPage',
            ),
            page(
              'schedules/:scheduleId',
              'rules',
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
            page(
              'integrations',
              'integrations',
              () => import('./pages/integrations/IntegrationsPage'),
              'IntegrationsPage',
            ),
            page(
              'integrations/crunchyroll',
              'crunchyroll',
              () => import('./pages/integrations/crunchyroll/CrunchyrollPage'),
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
            page(
              'integrations/away-from-home',
              'away_from_home',
              () => import('./pages/integrations/away/AwayFromHomePage'),
              'AwayFromHomePage',
            ),
            page(
              'integrations/away-from-home/phone-setup',
              'away_from_home',
              () => import('./pages/devices/away/PhoneSetupGuidePage'),
              'PhoneSetupGuidePage',
            ),
            // Each integration folder's pages (spa/src/integrations).
            ...ADMIN_FOLDERS.flatMap((folder) =>
              folder.pages.map((p) =>
                page(
                  p.path ? `integrations/${folder.key}/${p.path}` : `integrations/${folder.key}`,
                  `integration:${folder.key}`,
                  p.load,
                  p.name,
                ),
              ),
            ),
            page('system', 'system', () => import('./pages/system/SystemPage'), 'SystemPage'),
            ...OLD_SYSTEM_ADDRESSES,
            { path: '*', element: <NotFoundPage /> },
          ],
        },
      ],
    },
  ],
  { basename: '/app' },
);
