import { allowlistKeys, type NewAllowlistEntry } from '@/api/endpoints/allowlist';
import { deviceKeys } from '@/api/endpoints/devices';
import { domainKeys, type NewDomain, type TargetFilter } from '@/api/endpoints/domains';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import { userKeys } from '@/api/endpoints/users';
import type { AccessSelection } from '@/api/types';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import type { DomainMode } from '@/components/badges';

export const MODES: readonly DomainMode[] = ['splice', 'bump', 'trusted'];

/** Every domain / Always Allow change refreshes both lists, what each
 *  child and group can open, the groups' site counts and an answer of "Can
 *  they open it?". */
export const DOMAIN_INVALIDATE = [
  domainKeys.all,
  allowlistKeys.all,
  userKeys.all,
  deviceKeys.all,
  siteCheckKeys.all,
];

/** Inline markup allowed in Domains texts, for <Trans components>. */
export const RICH = { code: <code />, strong: <strong /> };

/** What the "Add a site" form asks for, whichever way the site is allowed. */
export type SiteFields = Omit<NewDomain & NewAllowlistEntry, 'access'>;

/** Whose sites a list shows. */
export type SitesOwner = Pick<TargetFilter, 'kind' | 'id'>;

/** Where an access selection keeps each kind. */
const IDS = { user: 'user_ids', group: 'group_ids', device: 'device_ids' } as const;

/** Who a new site is for to begin with: whoever the list shows. */
export const preselected = (owner: SitesOwner | null): AccessSelection =>
  owner === null ? EMPTY_ACCESS : { ...EMPTY_ACCESS, [IDS[owner.kind]]: [owner.id] };

export const isPicked = (access: AccessSelection, { kind, id }: SitesOwner) =>
  access[IDS[kind]].includes(id);
