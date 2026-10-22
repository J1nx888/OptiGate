import {
  faChartColumn,
  faClock,
  faDesktop,
  faGear,
  faGlobe,
  faHeartPulse,
  faPlug,
  faTags,
  faUsers,
  type IconDefinition,
} from '@fortawesome/free-solid-svg-icons';

export type NavKey =
  | 'report'
  | 'users'
  | 'domains'
  | 'categories'
  | 'schedules'
  | 'devices'
  | 'integrations'
  | 'crunchyroll'
  | 'youtube'
  | 'health'
  | 'health_overview'
  | 'health_interception'
  | 'health_host'
  | 'events'
  | 'settings'
  | 'settings_general'
  | 'settings_security'
  | 'settings_filtering'
  | 'settings_network'
  | 'settings_troubleshooting'
  | 'settings_devices'
  | 'settings_backup';

export interface NavItem {
  key: NavKey;
  to: string; // SPA path
  icon?: IconDefinition;
  badge?: 'pending' | 'health' | 'youtube';
  /** An integration's page: the sidebar says whether it is on (internal #172). */
  integration?: 'crunchyroll' | 'youtube';
  children?: NavItem[];
}

export const NAV_ITEMS: NavItem[] = [
  { key: 'report', to: '/report', icon: faChartColumn, badge: 'pending' },
  { key: 'users', to: '/users', icon: faUsers },
  { key: 'domains', to: '/domains', icon: faGlobe },
  { key: 'categories', to: '/categories', icon: faTags },
  { key: 'schedules', to: '/schedules', icon: faClock },
  { key: 'devices', to: '/devices', icon: faDesktop },
  {
    key: 'integrations',
    to: '/integrations',
    icon: faPlug,
    // A kid's YouTube request is waiting (owner request 2026-10-03).
    badge: 'youtube',
    children: [
      {
        key: 'crunchyroll',
        to: '/integrations/crunchyroll',
        integration: 'crunchyroll',
      },
      {
        key: 'youtube',
        to: '/integrations/youtube',
        badge: 'youtube',
        integration: 'youtube',
      },
    ],
  },
  {
    key: 'health',
    to: '/health',
    icon: faHeartPulse,
    badge: 'health',
    children: [
      { key: 'health_overview', to: '/health/overview', badge: 'health' },
      { key: 'health_interception', to: '/health/interception' },
      { key: 'health_host', to: '/health/host' },
      // Under Health since 2026-10-02 (owner); /events redirects here.
      { key: 'events', to: '/health/events' },
    ],
  },
  {
    key: 'settings',
    to: '/settings',
    icon: faGear,
    children: [
      { key: 'settings_general', to: '/settings/general' },
      { key: 'settings_security', to: '/settings/security' },
      { key: 'settings_filtering', to: '/settings/filtering' },
      { key: 'settings_network', to: '/settings/network' },
      {
        key: 'settings_troubleshooting',
        to: '/settings/troubleshooting',
      },
      { key: 'settings_devices', to: '/settings/devices' },
      { key: 'settings_backup', to: '/settings/backup' },
    ],
  },
];
