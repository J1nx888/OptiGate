/** The Rules page's tabs (internal #771), in the page's order. */
export const RULES_TABS = ['schedules', 'categories', 'sites', 'filters'] as const;

export type RulesTab = (typeof RULES_TABS)[number];

/** Each tab's folding sections. A name is also the address's #hash, which
 *  opens its tab, so links keep working only while the names stay. */
export const RULES_SECTIONS = {
  schedules: ['holidays', 'shift-mode', 'schedule-gaps'],
  categories: ['services', 'find-in-categories', 'category-refresh', 'category-catalog'],
  sites: [],
  filters: [
    'safe-search',
    'filter-lists',
    'custom-rules',
    'blocked-sites',
    'dns-resolver',
    'dns-protections',
    'check-a-name',
  ],
} as const satisfies Record<RulesTab, readonly string[]>;

export type RulesSection = (typeof RULES_SECTIONS)[RulesTab][number];

/** The Rules page's address, at one of its tabs. */
export const rulesPath = (tab: RulesTab) => `/rules?tab=${tab}`;

/** Its address at one folding section, which opens. */
export const rulesSectionPath = (section: RulesSection) => {
  const tab = RULES_TABS.find((each) => RULES_SECTIONS[each].some((name) => name === section));
  return `/rules?tab=${tab ?? RULES_TABS[0]}#${section}`;
};

/** Where the browser remembers whether a section is open. */
export const rememberedAs = (section: RulesSection) => `rules-${section}`;
