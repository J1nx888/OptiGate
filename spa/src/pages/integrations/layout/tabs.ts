/** An integration page's parts, by their names in the address (`?tab=`). */
export const TAB = {
  waiting: 'waiting',
  approved: 'approved',
  children: 'children',
  setup: 'setup',
} as const;

export type IntegrationTab = (typeof TAB)[keyof typeof TAB];

export const TAB_PARAM = 'tab';

/** The part a parent most likely came for. */
export function firstTab(enabled: boolean, waiting: boolean): IntegrationTab {
  if (!enabled) return TAB.setup;
  return waiting ? TAB.waiting : TAB.approved;
}
