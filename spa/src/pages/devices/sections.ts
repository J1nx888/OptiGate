/** The managed phone page's folding groups (internal #684), in the page's order.
 *  Each name is also the address's #hash, which the alerts link to
 *  (dashboard/services/device_alerts.py), so don't rename one alone. */
export const PHONE_SECTIONS = [
  'screen-time',
  'apps',
  'safety',
  'location-messages',
  'connection',
  'device-settings',
] as const;

export type PhoneSection = (typeof PHONE_SECTIONS)[number];

/** The safety alerts card above the groups. */
export const SAFETY_ALERTS = 'safety-alerts';

/** Where the browser remembers whether a group is open. */
export const rememberedAs = (section: PhoneSection) => `device-${section}`;

export const isPhoneSection = (name: string): name is PhoneSection =>
  PHONE_SECTIONS.some((section) => section === name);

/** A managed phone's page, at one of its parts. */
export const phonePath = (deviceId: number, part: PhoneSection | typeof SAFETY_ALERTS) =>
  `/devices/${String(deviceId)}#${part}`;
