import { settingsKeys } from '@/api/endpoints/settings';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';

/** Every Settings action refreshes the page's data, and takes away an answer
 *  of "Can they open it?" above Rules > Filters. */
export const SETTINGS_INVALIDATE = [settingsKeys.all, siteCheckKeys.filtersSaved];

/** Inline markup allowed in Settings texts, for <Trans components>. */
export const RICH = { strong: <strong />, code: <code />, em: <em /> };

/** Fixed: only the first part of the help page's address can change. */
export const HOME_SUFFIX = '.home';

/** The help page's address, as a parent would tell it to someone. */
export const helpPageHost = (prefix: string) => `${prefix}${HOME_SUFFIX}`;

/** Light, dark or as the device: the ways the dashboard can look. */
export const LOOKS = ['system', 'light', 'dark'] as const;
export const DEFAULT_LOOK = LOOKS[0];
