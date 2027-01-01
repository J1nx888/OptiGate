/** The Devices page's tabs (internal #771), in the page's order. */
export const DEVICES_TABS = ['devices', 'groups', 'away'] as const;

export type DevicesTab = (typeof DEVICES_TABS)[number];

/** The Devices page's address, at one of its tabs. */
export const devicesPath = (tab: DevicesTab) => `/devices?tab=${tab}`;

/** Whose devices the list shows, in the address. */
export const OWNER_PARAM = 'owner';
