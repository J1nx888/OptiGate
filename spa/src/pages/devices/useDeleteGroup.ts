import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import { type GroupRow, groupsApi } from '@/api/endpoints/devices';
import type { Deletion } from '@/hooks/useAskToDelete';
import { useActionMutation } from '@/hooks/useActionMutation';

import { DEVICE_INVALIDATE } from './shared';
import { devicesPath } from './tabs';

/** Deletes the group and goes back to the list. */
export function useDeleteGroup({ id, name }: Pick<GroupRow, 'id' | 'name'>): Deletion {
  const { t } = useTranslation('devices');
  const navigate = useNavigate();
  const remove = useActionMutation({
    mutationFn: groupsApi.remove,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => navigate(devicesPath('groups')),
  });
  return {
    title: t('group.delete'),
    hint: t('group.delete_hint'),
    question: t('group.delete_confirm', { name }),
    busy: remove.isPending,
    onDelete: () => {
      remove.mutate(id);
    },
  };
}
