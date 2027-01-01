import { useTranslation } from 'react-i18next';

import { groupsApi } from '@/api/endpoints/devices';
import type { SharedPause } from '@/api/endpoints/pause';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { PauseResumeButton } from '@/pages/home/PauseResumeButton';

import { DEVICE_INVALIDATE } from './shared';

/** Pauses every device in a group, or resumes them; both while only some of
 *  them are paused. Not there while the whole house is paused, which only its
 *  own Resume ends. */
export function GroupPauseButton({
  id,
  name,
  pause: { by, device_count: devices, paused_count: paused },
  primary,
}: {
  id: number;
  name: string;
  pause: SharedPause;
  primary?: boolean;
}) {
  const { t } = useTranslation(['devices', 'home']);
  const confirm = useConfirm();
  const pause = useActionMutation({ mutationFn: groupsApi.pause, invalidate: DEVICE_INVALIDATE });
  const resume = useActionMutation({ mutationFn: groupsApi.resume, invalidate: DEVICE_INVALIDATE });

  const askPause = async () => {
    const ok = await confirm({
      body: t('group.pause_confirm', { name }),
      confirmLabel: t('home:children.pause'),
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
      {paused < devices && <PauseResumeButton {...button} paused={false} />}
      {paused > 0 && <PauseResumeButton {...button} paused />}
    </>
  );
}
