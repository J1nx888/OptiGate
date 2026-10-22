import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { StatusChip } from '@/components/badges';
import { Hint } from '@/components/SectionCard';

/** One person's devices, as an integration that needs SSL-Bump sees them. */
export interface DeviceReadiness {
  /** The integration is switched on for this person. */
  enabled: boolean;
  /** How many of their devices it works on. */
  ready: number;
  /** The labels of the ones it won't work on. */
  blocked: string[];
}

interface DevicesReadyProps extends DeviceReadiness {
  blockedText: (devices: string) => string;
}

/** How many of a person's devices an integration works on, and the names
 *  of the ones it won't. */
export function DevicesReady({ enabled, ready, blocked, blockedText }: DevicesReadyProps) {
  const { t } = useTranslation('integrations');
  if (!enabled) return <Hint component="span">{t('devices.not_affected')}</Hint>;
  const count = ready + blocked.length;
  if (count === 0) return <Hint component="span">{t('devices.none')}</Hint>;
  const names = blocked.join(', ');
  return (
    <Stack spacing={0.5}>
      <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <span>{t('devices.ready', { ready, count })}</span>
        {blocked.length > 0 && (
          <StatusChip
            tone="pending"
            label={t('devices.wont_work', { count: blocked.length })}
            title={blockedText(names)}
          />
        )}
      </Stack>
      {blocked.length > 0 && <Hint variant="caption">{blockedText(names)}</Hint>}
    </Stack>
  );
}
