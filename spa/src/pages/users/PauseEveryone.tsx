import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { type ListedChild, userKeys, usersApi } from '@/api/endpoints/users';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Pauses the internet for every child, or resumes it once all are paused.
 *  Not there while the whole house is paused, which only its own Resume ends. */
export function PauseEveryone({ people }: { people: ListedChild[] }) {
  const { t } = useTranslation(['users', 'home']);
  const confirm = useConfirm();
  const invalidate = [userKeys.all];
  const pause = useActionMutation({ mutationFn: usersApi.bulkPause, invalidate });
  const resume = useActionMutation({ mutationFn: usersApi.bulkResume, invalidate });
  const ids = people.map((child) => child.id);
  const busy = pause.isPending || resume.isPending;

  const askPause = async () => {
    const ok = await confirm({
      body: t('list.pause_everyone_confirm'),
      confirmLabel: t('home:children.pause'),
    });
    if (ok) pause.mutate(ids);
  };

  if (people.some((child) => child.pause.by === 'house')) return null;
  return people.every((child) => child.pause.by) ? (
    <Button
      size="small"
      variant="contained"
      disabled={busy}
      onClick={() => {
        resume.mutate(ids);
      }}
    >
      {t('list.resume_everyone')}
    </Button>
  ) : (
    <Button
      size="small"
      variant="outlined"
      color="error"
      disabled={busy}
      onClick={() => void askPause()}
    >
      {t('list.pause_everyone')}
    </Button>
  );
}
