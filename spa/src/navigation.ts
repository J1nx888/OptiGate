import {
  faChartColumn,
  faChildren,
  faDesktop,
  faGear,
  faHouse,
  faPlug,
  faSliders,
  type IconDefinition,
} from '@fortawesome/free-solid-svg-icons';

import { AWAY_PATH } from './api/endpoints/awayFromHome';
import { ADMIN_FOLDERS } from './integrations/admin';
import { devicesPath } from './pages/devices/tabs';
import { RULES_TABS, rulesPath, type RulesTab } from './pages/rules/sections';
import {
  healthPath,
  type SettingKey,
  settingPath,
  SETTINGS,
  type SystemTab,
  systemPath,
  WHOLE_HOUSE,
} from './pages/system/sections';

export type NavKey =
  | 'home'
  | 'report'
  | 'alerts'
  | 'users'
  | 'rules'
  | RulesTab
  | 'devices'
  | 'device_groups'
  | 'integrations'
  | 'crunchyroll'
  | 'youtube'
  | 'away_from_home'
  | 'system'
  | SystemTab
  | 'whole_house'
  | `setting_${SettingKey}`;

/** An integration folder's sidebar entry and page title
 *  (spa/src/integrations): the `nav` text of the folder's own namespace. */
export type FolderNavKey = `integration:${string}`;

export type NavTitleKey = NavKey | FolderNavKey;

/** The integration folder a title key belongs to, else null. */
export function folderOf(key: NavTitleKey): string | null {
  return key.startsWith('integration:') ? key.slice('integration:'.length) : null;
}

/** A page in the menu. Its `key` is also the title key of its routes
 *  (router.tsx), which is how its group knows it is open. */
export interface NavPage {
  key: NavTitleKey;
  to: string; // SPA path
  icon?: IconDefinition;
  /** 'home': what waits for a parent. 'requests': kids' requests waiting
   *  on an integration folder's own page. */
  badge?: 'home' | 'health' | 'youtube' | 'requests';
  /** An integration's page: the sidebar says whether it is on (internal #172). */
  integration?: string;
}

export type NavGroupKey = 'integrations' | 'activity';

/** A part of the menu that folds open to its pages. */
export interface NavGroup {
  group: NavGroupKey;
  icon: IconDefinition;
  /** The mark it keeps while closed: 'requests' for every integration's. */
  badge?: 'requests';
  /** Open until a parent closes it. */
  startsOpen?: boolean;
  children: NavPage[];
}

/** The menu (internal #771): what a parent does daily first, then what they set
 *  up, then the box itself. */
export const NAV_ITEMS: (NavPage | NavGroup)[] = [
  { key: 'home', to: '/home', icon: faHouse, badge: 'home' },
  { key: 'users', to: '/users', icon: faChildren },
  { key: 'devices', to: '/devices', icon: faDesktop },
  { key: 'rules', to: '/rules', icon: faSliders },
  {
    group: 'integrations',
    icon: faPlug,
    badge: 'requests',
    startsOpen: true,
    children: [
      { key: 'integrations', to: '/integrations' },
      { key: 'away_from_home', to: AWAY_PATH, integration: 'away-from-home' },
      {
        key: 'youtube',
        to: '/integrations/youtube',
        badge: 'youtube',
        integration: 'youtube',
      },
      { key: 'crunchyroll', to: '/integrations/crunchyroll', integration: 'crunchyroll' },
      // Each integration folder's admin area, in name order.
      ...ADMIN_FOLDERS.map((folder): NavPage => ({
        key: `integration:${folder.key}`,
        to: `/integrations/${folder.key}`,
        badge: 'requests',
        integration: folder.key,
      })),
    ],
  },
  {
    group: 'activity',
    icon: faChartColumn,
    children: [
      { key: 'report', to: '/report' },
      { key: 'alerts', to: '/alerts' },
    ],
  },
  { key: 'system', to: '/system', icon: faGear, badge: 'health' },
];

/** Every page in the menu, groups opened out, and what is on the pages with
 *  tabs: the search on Home. */
export const NAV_PAGES: NavPage[] = [
  ...NAV_ITEMS.flatMap((item) => ('children' in item ? item.children : [item])),
  { key: 'device_groups', to: devicesPath('groups') },
  ...RULES_TABS.map((tab) => ({ key: tab, to: rulesPath(tab) })),
  { key: 'health', to: systemPath('health') },
  { key: 'whole_house', to: healthPath(WHOLE_HOUSE) },
  { key: 'settings', to: systemPath('settings') },
  ...Object.values(SETTINGS)
    .flat()
    .map((key): NavPage => ({ key: `setting_${key}`, to: settingPath(key) })),
  { key: 'events', to: systemPath('events') },
];

interface BottomBarItem {
  key: NavKey;
  to: string;
  icon: IconDefinition;
  /** It stands for this whole part of the menu, by its name. */
  group?: NavGroupKey;
}

/** Whether a page is in a part of the menu. */
export function isInGroup(key: NavTitleKey | undefined, group: NavGroupKey): boolean {
  return NAV_ITEMS.some(
    (item) =>
      'children' in item && item.group === group && item.children.some((page) => page.key === key),
  );
}

/** What a phone's bottom bar goes to; everything else is under More. */
export const BOTTOM_BAR: BottomBarItem[] = [
  { key: 'home', to: '/home', icon: faHouse },
  { key: 'users', to: '/users', icon: faChildren },
  { key: 'devices', to: '/devices', icon: faDesktop },
  { key: 'report', to: '/report', icon: faChartColumn, group: 'activity' },
];
