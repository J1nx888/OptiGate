import { useTranslation } from 'react-i18next';

import { type EntityOption, useEntityLookups } from '@/api/endpoints/lookups';
import type { AccessSelection } from '@/api/types';

import { useNameList } from './useNameList';

/** Who something is for, by name: "Ava and Ben", "everyone". Null until the
 *  names have loaded. */
export function useWhoNames(): (access: AccessSelection) => string | null {
  const { t } = useTranslation('integrations');
  const list = useNameList();
  const lookups = useEntityLookups().data;

  return (access) => {
    if (access.is_global) return t('page.everyone');
    if (!lookups) return null;

    const pick = (options: EntityOption[], ids: number[]) =>
      options.filter((option) => ids.includes(option.id)).map((option) => option.label);
    const names = [
      ...pick(lookups.users, access.user_ids),
      ...pick(lookups.groups, access.group_ids),
      ...pick(lookups.devices, access.device_ids),
    ];
    return names.length > 0 ? list(names) : t('page.no_one');
  };
}
