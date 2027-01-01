import { useTheme } from '@mui/material/styles';
import Typography from '@mui/material/Typography';
import { BarChart } from '@mui/x-charts/BarChart';
import { SparkLineChart } from '@mui/x-charts/SparkLineChart';
import { useTranslation } from 'react-i18next';

import type { ReportTraffic } from '@/api/endpoints/report';
import { Hint } from '@/components/SectionCard';
import { useBarAxis } from '@/components/timeRange';
import { formatHour } from '@/datetime/format';

// The charts of Behind the scenes (internal #145), without a card of their own.

const CHART_HEIGHT = 260;
const TREND_HEIGHT = 56;
const NAMES_WIDTH = 140;
const STACK = 'total';

/** Allowed and stopped lookups, one stacked bar each. */
export function LookupBars({
  xAxis,
  bars,
}: {
  xAxis: {
    data: string[];
    valueFormatter?: (value: string, context: { location: string }) => string;
  };
  bars: { allowed: number; blocked: number }[];
}) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  if (bars.every((bar) => bar.allowed + bar.blocked === 0)) return <Hint>{t('lookups.none')}</Hint>;
  return (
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
          label: t('lookups.columns.blocked'),
          data: bars.map((bar) => bar.blocked),
          stack: STACK,
          color: theme.palette.error.main,
        },
      ]}
      slotProps={{ legend: { position: { vertical: 'bottom', horizontal: 'center' } } }}
    />
  );
}

/** Lookups by hour of the day, added up over the period. */
export function HourBars({ hours }: { hours: ReportTraffic['hours'] }) {
  return <LookupBars xAxis={{ data: hours.map(({ hour }) => formatHour(hour)) }} bars={hours} />;
}

/** What stopped the most, or was stopped the most, by name. */
export function StopsByName({
  title,
  rows,
  tone,
}: {
  title: string;
  rows: { name: string; count: number }[];
  tone: 'error' | 'warning';
}) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  return (
    <div>
      <Typography component="h3" variant="subtitle2">
        {title}
      </Typography>
      {rows.length === 0 ? (
        <Hint>{t('lookups.none')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          layout="horizontal"
          yAxis={[{ scaleType: 'band', data: rows.map(({ name }) => name), width: NAMES_WIDTH }]}
          xAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('lookups.stops'),
              data: rows.map(({ count }) => count),
              color: theme.palette[tone].main,
            },
          ]}
          hideLegend
        />
      )}
    </div>
  );
}

/** One value per bar of the period, as a small line. */
export function Trend({
  label,
  traffic,
  values,
  tone,
}: {
  label: string;
  traffic: ReportTraffic;
  values: number[];
  tone: 'error' | 'warning';
}) {
  const theme = useTheme();
  const xAxis = useBarAxis(traffic.bars, traffic.unit);
  if (values.length < 2) return null;
  return (
    <div role="img" aria-label={label}>
      <SparkLineChart
        height={TREND_HEIGHT}
        data={values}
        color={theme.palette[tone].main}
        showTooltip
        showHighlight
        xAxis={{ scaleType: 'point', ...xAxis }}
      />
    </div>
  );
}
