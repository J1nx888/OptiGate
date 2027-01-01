import { useTranslation } from 'react-i18next';

import { useEntityLookups } from '@/api/endpoints/lookups';

import type { PickerOption } from './EntityPicker';

type TargetKind = 'user' | 'group' | 'device';

/** "Everyone" (`allLabel`, id '') then every person, group and device as
 *  `kind:id`, the filter the Domains and Report pages share. `loading` is
 *  true until the lookups arrive. */
export function useTargetOptions(allLabel: string) {
  const { t } = useTranslation('domains');
  const lookups = useEntityLookups();
  const option = (kind: TargetKind, entity: { id: number; label: string }) => ({
    id: `${kind}:${String(entity.id)}`,
    label: t('filter.option', { label: entity.label, kind: t(`filter.kinds.${kind}`) }),
  });
  const options: PickerOption<string>[] = [
    { id: '', label: allLabel },
    ...(lookups.data?.users ?? []).map((u) => option('user', u)),
    ...(lookups.data?.groups ?? []).map((g) => option('group', g)),
    ...(lookups.data?.devices ?? []).map((d) => option('device', d)),
  ];
  return { options, loading: lookups.isPending };
}
