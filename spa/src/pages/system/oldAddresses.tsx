import type { RouteObject } from 'react-router';

import { SystemRedirect } from './SystemRedirect';

/** The addresses that became tabs of the System page, for bookmarks and for
 *  links given before. */
export const OLD_SYSTEM_ADDRESSES: RouteObject[] = [
  { path: 'health', element: <SystemRedirect tab="health" /> },
  { path: 'health/overview', element: <SystemRedirect tab="health" /> },
  { path: 'health/interception', element: <SystemRedirect tab="health" /> },
  { path: 'health/host', element: <SystemRedirect tab="health" /> },
  { path: 'health/events', element: <SystemRedirect tab="events" /> },
  { path: 'events', element: <SystemRedirect tab="events" /> },
  { path: 'settings', element: <SystemRedirect tab="settings" /> },
  { path: 'settings/general', element: <SystemRedirect tab="settings" at="you" /> },
  { path: 'settings/security', element: <SystemRedirect tab="settings" at="you" /> },
  { path: 'settings/network', element: <SystemRedirect tab="settings" at="home-network" /> },
  { path: 'settings/troubleshooting', element: <SystemRedirect tab="settings" at="help-page" /> },
  { path: 'settings/devices', element: <SystemRedirect tab="settings" at="many-devices" /> },
  { path: 'settings/backup', element: <SystemRedirect tab="settings" at="backup-and-updates" /> },
];
