import { useTranslation } from 'react-i18next';

import type { ChildNow } from '@/api/endpoints/home';
import { userKeys, usersApi } from '@/api/endpoints/users';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { PauseResumeButton } from './PauseResumeButton';

/** Pauses the internet on all of a child's devices, or resumes it; both while
 *  only some of them are paused. Not there while the whole house is paused,
 *  which only its own Resume ends. */
export function PauseButton({ child, primary = false }: { child: ChildNow; primary?: boolean }) {
  const { t } = useTranslation('home');
  const confirm = useConfirm();
  const invalidate = [userKeys.all];
  const pause = useActionMutation({ mutationFn: usersApi.pause, invalidate });
  const resume = useActionMutation({ mutationFn: usersApi.resume, invalidate });
  const { id, name } = child;
  const { by, paused_count: paused } = child.pause;

  const askPause = async () => {
    const ok = await confirm({
      body: t('children.pause_confirm', { name }),
      confirmLabel: t('children.pause'),
    });
    if (ok) pause.mutate(id);
  };

  if (by === 'house') return null;
  const button = {
    name,
    primary,
    busy: pause.isPending || resume.isPending,
    onPause: () => void askPause(),
    onResume: () => {
      resume.mutate(id);
    },
  };
  return (
    <>
      {by === null && <PauseResumeButton {...button} paused={false} />}
      {(by !== null || paused > 0) && <PauseResumeButton {...button} paused />}
    </>
  );
}
