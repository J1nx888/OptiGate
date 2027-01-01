import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import { type UserDetail, usersApi } from '@/api/endpoints/users';
import type { Deletion } from '@/hooks/useAskToDelete';
import { useActionMutation } from '@/hooks/useActionMutation';
import { DEVICE_INVALIDATE } from '@/pages/devices/shared';

/** Deletes the child and goes back to the list. */
export function useDeleteChild({ user, now: { pause } }: UserDetail): Deletion {
  const { t } = useTranslation('users');
  const navigate = useNavigate();
  const remove = useActionMutation({
    mutationFn: usersApi.remove,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => navigate('/users'),
  });
  const { id, display_name: name } = user;
  const whatOfThePause = () => {
    if (pause.by === 'house') return t('account.delete_house_paused');
    if (pause.by === 'person') return t('account.delete_resumes', { name });
    return pause.paused_count > 0 ? t('account.delete_some_paused') : '';
  };
  return {
    title: t('account.delete'),
    hint: t('account.delete_hint'),
    question: `${t('account.delete_confirm', { name })} ${whatOfThePause()}`.trimEnd(),
    busy: remove.isPending,
    onDelete: () => {
      remove.mutate(id);
    },
  };
}
