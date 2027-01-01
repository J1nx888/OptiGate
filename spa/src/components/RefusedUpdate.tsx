import Alert from '@mui/material/Alert';
import { useTranslation } from 'react-i18next';

import type { RefusedAppUpdate } from '@/api/endpoints/awayFromHome';

const REASONS = [
  'too_large',
  'no_room',
  'changed',
  'unreadable',
  'other_app',
  'other_version',
  'other_key',
  'not_downloaded',
  'not_installed',
] as const;

/** The OptiGate app update a phone couldn't take, and why (internal #599). */
export function RefusedUpdate({ name, update }: { name: string; update: RefusedAppUpdate }) {
  const { t } = useTranslation('away');
  const known = REASONS.find((reason) => reason === update.reason);
  return (
    <Alert severity="warning">
      {t('app.refused', {
        name,
        version: update.version,
        why: known ? t(`app.refused_why.${known}`) : update.reason,
      })}
    </Alert>
  );
}
