import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { Pause } from '@/api/endpoints/pause';
import { AppLink } from '@/components/AppLink';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/** Whose pause it is, and since when. `owner`: whose device it is, on the
 *  page of a device. */
export function PauseNote({ pause, owner }: { pause: Pause; owner?: string | null }) {
  const { t } = useTranslation('home');
  const at = formatTimestamp(pause.since, useHouseholdZone());
  if (pause.by === 'house') {
    return (
      <Typography variant="body2">
        {t('children.paused_house', { at })}{' '}
        <AppLink to="/devices">{t('children.paused_house_resume')}</AppLink>
      </Typography>
    );
  }
  return (
    <Typography variant="body2">
      {pause.by === 'person' && owner
        ? t('children.paused_owner', { name: owner, at })
        : t('children.paused_since', { at })}
    </Typography>
  );
}
