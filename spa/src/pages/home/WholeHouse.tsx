import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { devicesApi } from '@/api/endpoints/devices';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { DEVICE_INVALIDATE } from '@/pages/devices/shared';

/** Pauses the internet for every device, or says since when it is paused
 *  and resumes it. */
export function WholeHouse({ pausedAt }: { pausedAt: string | null }) {
  const { t } = useTranslation(['home', 'devices']);
  const confirm = useConfirm();
  const pause = useActionMutation({
    mutationFn: devicesApi.pauseAll,
    invalidate: DEVICE_INVALIDATE,
  });
  const resume = useActionMutation({
    mutationFn: devicesApi.resumeAll,
    invalidate: DEVICE_INVALIDATE,
  });
  const askPause = async () => {
    const ok = await confirm({
      body: t('devices:pause_all.confirm'),
      confirmLabel: t('devices:pause_all.pause'),
    });
    if (ok) pause.mutate();
  };
  return pausedAt ? (
    <Alert
      severity="warning"
      action={
        <Button
          color="inherit"
          size="small"
          disabled={resume.isPending}
          onClick={() => {
            resume.mutate();
          }}
        >
          {t('devices:pause_all.resume')}
        </Button>
      }
    >
      {t('system.house_paused')} <Timestamp value={pausedAt} />
    </Alert>
  ) : (
    <Box>
      <Button
        color="error"
        size="small"
        variant="outlined"
        disabled={pause.isPending}
        onClick={() => void askPause()}
      >
        {t('devices:pause_all.pause')}
      </Button>
    </Box>
  );
}
