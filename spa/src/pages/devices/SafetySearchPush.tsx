import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

/** Whether a phone's search alerts push, or are only listed (internal #535; owner, 2026-12-04: listed by default).
 *  Changed at home only. */
export function SafetySearchPush({
  deviceId,
  push,
  remote,
}: {
  deviceId: number;
  push: boolean;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const set = useActionMutation({
    mutationFn: awayApi.setSafetySearchPush,
    invalidate: AWAY_INVALIDATE,
  });

  return (
    <Stack spacing={0.5}>
      <FormControlLabel
        control={
          <Switch
            checked={push}
            disabled={remote || set.isPending}
            onChange={(event) => {
              set.mutate({ deviceId, push: event.target.checked });
            }}
          />
        }
        label={t('safety.categories.search_push.label')}
      />
      <Hint>{t('safety.categories.search_push.hint')}</Hint>
    </Stack>
  );
}
