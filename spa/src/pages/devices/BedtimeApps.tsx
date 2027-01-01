import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type PhoneAppLists } from '@/api/endpoints/awayFromHome';
import { PhoneAppPicker } from '@/components/PhoneAppPicker';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

/** The person's apps that keep working at bedtime on all their managed
 *  phones (internal #214 Phase 2 slice 4), on the device page's Manage card. */
export function BedtimeAppsSection({
  deviceId,
  person,
  bedtime,
}: {
  deviceId: number;
  person: string;
  bedtime: PhoneAppLists;
}) {
  const { t } = useTranslation('away');
  const save = useActionMutation({
    mutationFn: awayApi.setBedtimeApps,
    invalidate: AWAY_INVALIDATE,
  });

  return (
    <Stack spacing={1.5}>
      <Typography variant="subtitle1" component="h3">
        {t('screen_time.bedtime_title', { name: person })}
      </Typography>
      <Hint>{t('screen_time.bedtime_hint', { name: person })}</Hint>
      <PhoneAppPicker
        lists={bedtime}
        label={t('screen_time.bedtime_title', { name: person })}
        busy={save.isPending}
        onSave={(packages) => {
          save.mutate({ deviceId, packages });
        }}
      />
    </Stack>
  );
}
