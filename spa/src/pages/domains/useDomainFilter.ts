import { useListParams } from '@/hooks/useListParams';

import type { SitesOwner } from './shared';

const TARGET = /^(user|group|device):(\d+)$/;

/** Who a `kind:id` target names; null for everyone. */
export function ownerOf(target: string): SitesOwner | null {
  const [, kind, id] = TARGET.exec(target) ?? [];
  return kind === undefined ? null : { kind: kind as SitesOwner['kind'], id: Number(id) };
}

/** The classic Domains URLs used ?user_id= / ?group_id= / ?device_id=; the
 *  SPA uses ?target=kind:id. Accept both, write only target. */
export function useDomainFilter() {
  const params = useListParams();
  // A missing or empty legacy param falls through to the next one.
  const legacyKey = (['user', 'group', 'device'] as const).find((kind) => params.get(`${kind}_id`));
  const legacy = legacyKey ? `${legacyKey}:${params.get(`${legacyKey}_id`) ?? ''}` : '';
  const target = params.get('target') ?? legacy;
  const setTarget = (next: string) => {
    params.update({
      target: next || null,
      user_id: null,
      group_id: null,
      device_id: null,
      q: null,
    });
  };
  return { params, target, setTarget };
}
