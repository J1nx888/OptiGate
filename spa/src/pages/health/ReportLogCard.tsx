import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { HealthView } from '@/api/endpoints/health';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';

import { CardTitle } from './CardTitle';

/** Activity rows the proxy's log writers dropped because their queue was
 *  full (common/access_log_writer.py). Filtering is never affected. */
export function ReportLogCard({ log }: { log: HealthView['report_log'] }) {
  const { t } = useTranslation('health');
  const complete = log.dropped === 0;
  return (
    <SectionCard
      title={<CardTitle title={t('report_log.title')} subtitle={t('report_log.subtitle')} />}
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <StatusChip
          tone={complete ? 'allowed' : 'pending'}
          label={complete ? t('report_log.complete') : t('report_log.gaps')}
        />
        <Typography variant="body2">
          {complete
            ? t('report_log.none_dropped')
            : t('report_log.dropped', { count: log.dropped })}
        </Typography>
      </Stack>
      {!complete && (
        <Typography variant="body2">
          {t('report_log.last_dropped')} <Timestamp value={log.last_dropped_at} />
        </Typography>
      )}
      <Hint>{t('report_log.about')}</Hint>
    </SectionCard>
  );
}
