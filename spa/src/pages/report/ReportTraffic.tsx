import Grid from '@mui/material/Grid';
import { useTheme } from '@mui/material/styles';
import Typography from '@mui/material/Typography';
import { BarChart } from '@mui/x-charts/BarChart';
import { SparkLineChart } from '@mui/x-charts/SparkLineChart';
import type { TFunction } from 'i18next';
import { DateTime } from 'luxon';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { ReportTraffic, TrafficRule } from '@/api/endpoints/report';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatHour, formatMonthDay, formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { formatNumber } from '@/i18n/formatNumber';

const CHART_HEIGHT = 260;
const TREND_HEIGHT = 56;
const STACK = 'total';

/** How much ordinary traffic was unwanted, and how much the household's own
 *  rules stopped (internal #145). Follows who and the period, never the Result
 *  filter or the two switches. */
export function TrafficFigures({ traffic }: { traffic: ReportTraffic }) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();

  if (!traffic.counted_from) {
    return (
      <SectionCard title={t('traffic.unwanted_title')}>
        <Hint>{t('traffic.not_counting')}</Hint>
      </SectionCard>
    );
  }

  const firstDay = traffic.daily[0]?.date ?? '';
  const startedInPeriod =
    (DateTime.fromISO(traffic.counted_from, { zone: 'utc' }).setZone(zone).toISODate() ?? '') >=
    firstDay;

  return (
    <>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <UnwantedCard traffic={traffic} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <OwnRulesCard traffic={traffic} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <RulesChart rules={traffic.by_rule} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <TopUnwantedChart top={traffic.top_unwanted} />
        </Grid>
        <Grid size={12}>
          <HoursChart hours={traffic.hours} />
        </Grid>
      </Grid>
      <Hint sx={{ mb: 2 }}>
        {startedInPeriod && (
          <>{t('traffic.counted_from', { when: formatTimestamp(traffic.counted_from, zone) })} </>
        )}
        {t('traffic.hint')}
      </Hint>
    </>
  );
}

function Headline({ children }: { children: ReactNode }) {
  return (
    <Typography variant="h3" component="p">
      {children}
    </Typography>
  );
}

function UnwantedCard({ traffic }: { traffic: ReportTraffic }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  const { count, regular, pct } = traffic.unwanted;
  return (
    <SectionCard title={t('traffic.unwanted_title')}>
      <Headline>{pct === null ? '--' : t('stats.pct', { pct: formatNumber(pct) })}</Headline>
      <Hint>
        {t('traffic.unwanted_body', {
          unwanted: formatNumber(count),
          regular: formatNumber(regular),
        })}
      </Hint>
      <Trend
        label={t('traffic.unwanted_trend')}
        days={traffic.daily.map((d) => d.date)}
        values={traffic.daily.map((d) =>
          d.regular ? Math.round((d.unwanted / d.regular) * 1000) / 10 : 0,
        )}
        color={theme.palette.warning.main}
      />
    </SectionCard>
  );
}

function OwnRulesCard({ traffic }: { traffic: ReportTraffic }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  return (
    <SectionCard title={t('traffic.own_title')}>
      <Headline>{formatNumber(traffic.own_rules.count)}</Headline>
      <Hint>{t('traffic.own_body')}</Hint>
      <Trend
        label={t('traffic.own_trend')}
        days={traffic.daily.map((d) => d.date)}
        values={traffic.daily.map((d) => d.own_rules)}
        color={theme.palette.error.main}
      />
    </SectionCard>
  );
}

/** One value per day of the period, as a small line. */
function Trend({
  label,
  days,
  values,
  color,
}: {
  label: string;
  days: string[];
  values: number[];
  color: string;
}) {
  if (values.length < 2) return null;
  return (
    <div role="img" aria-label={label}>
      <SparkLineChart
        height={TREND_HEIGHT}
        data={values}
        color={color}
        showTooltip
        showHighlight
        xAxis={{ scaleType: 'point', data: days.map(formatMonthDay) }}
      />
    </div>
  );
}

function ruleLabel(rule: TrafficRule, t: TFunction<'report'>): string {
  return rule.rule === 'category' && rule.name ? rule.name : t(`traffic.rules.${rule.rule}`);
}

/** Which of the household's rules stopped the most. */
function RulesChart({ rules }: { rules: TrafficRule[] }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  return (
    <SectionCard title={t('traffic.by_rule_title')}>
      {rules.length === 0 ? (
        <Hint>{t('traffic.none')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          layout="horizontal"
          yAxis={[{ scaleType: 'band', data: rules.map((r) => ruleLabel(r, t)), width: 140 }]}
          xAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('traffic.blocks'),
              data: rules.map((r) => r.count),
              color: theme.palette.error.main,
            },
          ]}
          hideLegend
        />
      )}
    </SectionCard>
  );
}

/** The ad, tracker and malware hosts AdGuard's lists blocked most. */
function TopUnwantedChart({ top }: { top: { domain: string; count: number }[] }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  return (
    <SectionCard title={t('traffic.top_unwanted_title')}>
      {top.length === 0 ? (
        <Hint>{t('traffic.none')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          layout="horizontal"
          yAxis={[{ scaleType: 'band', data: top.map((d) => d.domain), width: 140 }]}
          xAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('traffic.blocks'),
              data: top.map((d) => d.count),
              color: theme.palette.warning.main,
            },
          ]}
          hideLegend
        />
      )}
    </SectionCard>
  );
}

/** DNS lookups by hour of the day, added up over the period. */
function HoursChart({ hours }: { hours: ReportTraffic['hours'] }) {
  const { t } = useTranslation('report');
  const theme = useTheme();
  const total = hours.reduce((sum, h) => sum + h.allowed + h.blocked, 0);
  return (
    <SectionCard title={t('traffic.hours_title')}>
      {total === 0 ? (
        <Hint>{t('traffic.none')}</Hint>
      ) : (
        <BarChart
          height={CHART_HEIGHT}
          xAxis={[{ scaleType: 'band', data: hours.map((h) => formatHour(h.hour)) }]}
          yAxis={[{ tickMinStep: 1 }]}
          series={[
            {
              label: t('stats.allowed'),
              data: hours.map((h) => h.allowed),
              stack: STACK,
              color: theme.palette.success.main,
            },
            {
              label: t('stats.blocked'),
              data: hours.map((h) => h.blocked),
              stack: STACK,
              color: theme.palette.error.main,
            },
          ]}
          slotProps={{ legend: { position: { vertical: 'bottom', horizontal: 'center' } } }}
        />
      )}
      <Hint>{t('traffic.hours_hint')}</Hint>
    </SectionCard>
  );
}
