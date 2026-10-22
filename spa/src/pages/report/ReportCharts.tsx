import { useTheme } from '@mui/material/styles';
import { BarChart } from '@mui/x-charts/BarChart';
import { useTranslation } from 'react-i18next';

import type { ReportDay } from '@/api/endpoints/report';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatMonthDay } from '@/datetime/format';

const CHART_HEIGHT = 260;
const STACK = 'total';

/** Stacked allowed/blocked bars per local day (legacy Chart.js "Activity"
 *  chart, D18-3). */
export function ActivityChart({ daily, days }: { daily: ReportDay[]; days: number }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  const total = daily.reduce((sum, d) => sum + d.allowed + d.blocked, 0);
  return (
    <SectionCard title={t('charts.activity', { count: days })}>
      {total === 0 ? (
        <Hint>{t('empty')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          xAxis={[
            {
              scaleType: 'band',
              data: daily.map((d) => formatMonthDay(d.date)),
            },
          ]}
          yAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('stats.allowed'),
              data: daily.map((d) => d.allowed),
              stack: STACK,
              color: theme.palette.success.main,
            },
            {
              label: t('stats.blocked'),
              data: daily.map((d) => d.blocked),
              stack: STACK,
              color: theme.palette.error.main,
            },
          ]}
          slotProps={{ legend: { position: { vertical: 'bottom', horizontal: 'center' } } }}
        />
      )}
    </SectionCard>
  );
}

/** The 8 busiest domains under the current filter. */
export function TopDomainsChart({ top }: { top: { domain: string; count: number }[] }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  return (
    <SectionCard title={t('charts.top_domains')}>
      {top.length === 0 ? (
        <Hint>{t('empty')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          layout="horizontal"
          yAxis={[{ scaleType: 'band', data: top.map((d) => d.domain), width: 140 }]}
          xAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('charts.requests'),
              data: top.map((d) => d.count),
              color: theme.palette.primary.main,
            },
          ]}
          hideLegend
        />
      )}
    </SectionCard>
  );
}
