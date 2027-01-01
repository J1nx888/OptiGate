import type { AreaStatus } from '@/api/endpoints/health';

/** The System page's tabs (internal #771), in the page's order. */
export const SYSTEM_TABS = ['health', 'settings', 'events'] as const;

export type SystemTab = (typeof SYSTEM_TABS)[number];

/** The Settings tab's rows under their headings, in the page's order. A name
 *  is also the address's #hash, so links keep working only while it stays. */
export const SETTINGS = {
  you: ['look', 'sign-in', 'time-zone', 'child-alerts'],
  'backup-and-updates': ['backup', 'updates', 'dns-version'],
  'home-network': ['home-addresses', 'discovery', 'home-names', 'help-page', 'certificate'],
  'many-devices': ['import-devices', 'old-devices'],
  experts: ['own-address', 'interruptions'],
} as const;

export type SettingsGroup = keyof typeof SETTINGS;
export type SettingKey = (typeof SETTINGS)[SettingsGroup][number];

export const SETTINGS_GROUPS = Object.keys(SETTINGS) as SettingsGroup[];

/** Where the Health tab turns filtering off and on for the whole house. */
export const WHOLE_HOUSE = 'interception-switch';

/** The System page's address, at one of its tabs. */
export const systemPath = (tab: SystemTab) => `/system?tab=${tab}`;

/** Its address at a setting, which opens, or at a heading of settings. */
export const settingPath = (name: SettingKey | SettingsGroup) =>
  `${systemPath('settings')}#${name}`;

/** Its address at a part of the box, which opens, or at the switch. */
export const healthPath = (anchor: AreaStatus['anchor']) => `${systemPath('health')}#${anchor}`;
