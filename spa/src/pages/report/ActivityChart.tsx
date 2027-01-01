import { useTheme } from '@mui/material/styles';
import { BarChart } from '@mui/x-charts/BarChart';
import { useTranslation } from 'react-i18next';

import type { ReportBar } from '@/api/endpoints/report';
import type { PeriodUnit } from '@/api/types';
import { Hint } from '@/components/SectionCard';
import { useBarAxis } from '@/components/timeRange';

const CHART_HEIGHT = 170;
const STACK = 'total';

/** Allowed and blocked over the time chosen, on the household's clock (internal #254). */
export function ActivityChart({ bars, unit }: { bars: ReportBar[]; unit: PeriodUnit }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  const xAxis = useBarAxis(bars, unit);
  return (
    <figure aria-label={t('chart.label')} style={{ margin: 0 }}>
      <BarChart
        height={CHART_HEIGHT}
        xAxis={[{ scaleType: 'band', ...xAxis }]}
        yAxis={[{ tickMinStep: 1 }]}
        series={[
          {
            label: t('chart.allowed'),
            data: bars.map((bar) => bar.allowed),
            stack: STACK,
            color: theme.palette.success.main,
          },
          {
            label: t('chart.blocked'),
            data: bars.map((bar) => bar.blocked),
            stack: STACK,
            color: theme.palette.error.main,
          },
        ]}
        slotProps={{ legend: { position: { vertical: 'bottom', horizontal: 'center' } } }}
      />
      <Hint component="figcaption">
        {t(`chart.bars.${unit}`)}
        {bars.some((bar) => bar.partial) && <> {t('chart.partial')}</>}
      </Hint>
    </figure>
  );
}
