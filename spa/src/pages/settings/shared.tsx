import { settingsKeys } from '@/api/endpoints/settings';

/** Every Settings action refreshes the page's data. */
export const SETTINGS_INVALIDATE = [settingsKeys.all];

/** Inline markup allowed in Settings texts, for <Trans components>. */
export const RICH = { strong: <strong />, code: <code />, em: <em /> };
