import { allowlistKeys } from '@/api/endpoints/allowlist';
import { domainKeys } from '@/api/endpoints/domains';
import { userKeys } from '@/api/endpoints/users';
import type { DomainMode } from '@/components/badges';

export const MODES: readonly DomainMode[] = ['splice', 'bump', 'trusted'];

/** Every domain / Always Allow change refreshes both lists and the Users
 *  page's "N assigned" counts. */
export const DOMAIN_INVALIDATE = [domainKeys.all, allowlistKeys.all, userKeys.all];

/** Inline markup allowed in Domains texts, for <Trans components>. */
export const RICH = { code: <code />, strong: <strong /> };
