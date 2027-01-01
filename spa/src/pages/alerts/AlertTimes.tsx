import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { SafetyFinding } from '@/api/endpoints/awayFromHome';

import type { AlertGroup } from './AlertGroup';
import { useAlertTimes } from './useAlertTimes';

/** A group's alerts, by when each was found: showing one opens it. */
export function AlertTimes({
  group,
  asOf,
  shown,
  busy,
  onShow,
}: {
  group: AlertGroup;
  asOf: number;
  shown: SafetyFinding;
  busy: boolean;
  onShow: (alert: SafetyFinding) => void;
}) {
  const { t } = useTranslation('away');
  const times = useAlertTimes(asOf);

  return (
    <Stack
      direction="row"
      role="group"
      aria-label={t('safety.alerts.times')}
      useFlexGap
      sx={{ flexWrap: 'wrap', gap: 1 }}
    >
      {group.alerts.map((alert) => (
        <Button
          key={alert.id}
          size="small"
          variant={alert.id === shown.id ? 'contained' : 'outlined'}
          aria-pressed={alert.id === shown.id}
          disabled={busy}
          onClick={() => {
            if (alert.id !== shown.id) onShow(alert);
          }}
        >
          {times.alone(alert)}
        </Button>
      ))}
    </Stack>
  );
}
