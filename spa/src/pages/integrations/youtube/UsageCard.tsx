import Alert from '@mui/material/Alert';
import LinearProgress from '@mui/material/LinearProgress';
import Stack from '@mui/material/Stack';
import { useTheme } from '@mui/material/styles';
import Typography from '@mui/material/Typography';
import { BarChart } from '@mui/x-charts/BarChart';
import { useTranslation } from 'react-i18next';

import { type YouTubePurpose, useYouTubeUsageQuery } from '@/api/endpoints/youtube';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { formatNumber } from '@/i18n/formatNumber';

const PURPOSES: YouTubePurpose[] = ['search', 'sync', 'approval', 'resolve'];
const STACK = 'units';

export function UsageCard() {
  const { t } = useTranslation('integrations');
  const theme = useTheme();
  const query = useYouTubeUsageQuery();
  const colors: Record<YouTubePurpose, string> = {
    search: theme.palette.primary.main,
    sync: theme.palette.success.main,
    approval: theme.palette.warning.main,
    resolve: theme.palette.text.secondary,
  };
  return (
    <SectionCard title={t('youtube.usage.title')}>
      <QueryState query={query}>
        {(u) => (
          <Stack spacing={2}>
            {u.exhausted && <Alert severity="error">{t('youtube.usage.exhausted')}</Alert>}
            <div>
              <Typography>
                {t('youtube.usage.today', {
                  used: formatNumber(u.units_used),
                  limit: formatNumber(u.daily_limit),
                  percent: u.percent,
                })}
              </Typography>
              <LinearProgress
                variant="determinate"
                value={u.percent}
                aria-label={t('youtube.usage.today_aria')}
                color={u.percent >= 90 ? 'error' : 'primary'}
              />
            </div>
            {u.search_exhausted && (
              <Alert severity="warning">{t('youtube.usage.search_exhausted')}</Alert>
            )}
            <div>
              <Typography>
                {t('youtube.usage.searches_today', {
                  used: formatNumber(u.searches_used),
                  limit: formatNumber(u.search_limit),
                })}
              </Typography>
              <LinearProgress
                variant="determinate"
                value={Math.min(
                  100,
                  u.search_limit ? (u.searches_used * 100) / u.search_limit : 100,
                )}
                aria-label={t('youtube.usage.searches_aria')}
                color={u.search_exhausted ? 'warning' : 'primary'}
              />
              <Hint>
                {t('youtube.usage.resets')} <Timestamp value={u.next_reset_at} /> ·{' '}
                {t('youtube.usage.separate')}
              </Hint>
            </div>
            <Typography variant="body2">
              {PURPOSES.map(
                (p) => t(`youtube.usage.purpose.${p}`) + `: ${formatNumber(u.by_purpose[p])}`,
              ).join(' · ')}
            </Typography>
            <BarChart
              height={220}
              xAxis={[{ scaleType: 'band', data: u.history.map((d) => d.day.slice(5)) }]}
              series={PURPOSES.map((p) => ({
                label: t(`youtube.usage.purpose.${p}`),
                data: u.history.map((d) => d[p]),
                stack: STACK,
                color: colors[p],
              }))}
            />
            {u.last_error && (
              <Hint>
                {t('youtube.usage.last_error', {
                  outcome: u.last_error.outcome,
                  method: u.last_error.method,
                })}{' '}
                <Timestamp value={u.last_error.ts} />
              </Hint>
            )}
            <Hint>{t('youtube.usage.plays_free')}</Hint>
          </Stack>
        )}
      </QueryState>
    </SectionCard>
  );
}
