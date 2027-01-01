import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { AlertGroup } from './AlertGroup';
import { MARK_NAMES, type MarkName, markOf } from './marks';

/** How a parent dealt with the alerts. A mark covers all of a group; it asks
 *  first while some of them were never opened (owner, 2026-12-22). */
export function AlertMarks({
  group,
  unopened,
  asking,
  busy,
  onMark,
  onOpenFirst,
  onDelete,
}: {
  group: AlertGroup;
  unopened: number;
  /** The mark that waits for the answer. */
  asking: MarkName | null;
  busy: boolean;
  onMark: (name: MarkName) => void;
  onOpenFirst: () => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation('away');
  const count = group.alerts.length;

  if (asking && unopened > 0) {
    return (
      <Alert severity="warning">
        {t('safety.alerts.unopened.question', { count: unopened, all: count })}
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, mt: 1 }}>
          <Button variant="contained" size="small" disabled={busy} onClick={onOpenFirst}>
            {t('safety.alerts.unopened.open_first', { count: unopened })}
          </Button>
          <Button
            color="inherit"
            size="small"
            disabled={busy}
            onClick={() => {
              onMark(asking);
            }}
          >
            {t('safety.alerts.unopened.mark_all', { count })}
          </Button>
        </Stack>
      </Alert>
    );
  }

  return (
    <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
      {MARK_NAMES.map((name, index) => (
        <Button
          key={name}
          size="small"
          variant={index === 0 ? 'contained' : 'outlined'}
          disabled={busy || group.alerts.every((alert) => markOf(alert) === name)}
          onClick={() => {
            onMark(name);
          }}
        >
          {t(`safety.alerts.mark.${name}`)}
        </Button>
      ))}
      <Button color="error" size="small" disabled={busy} onClick={onDelete} sx={{ ml: 'auto' }}>
        {t('safety.alerts.delete_alert.button', { count })}
      </Button>
    </Stack>
  );
}
