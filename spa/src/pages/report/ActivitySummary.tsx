import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { ReportResponse } from '@/api/endpoints/report';
import { Hint } from '@/components/SectionCard';
import { usePeriodLabel } from '@/components/timeRange';
import { formatNumber } from '@/i18n/formatNumber';

/** One sentence with the totals, and what they leave out. */
export function ActivitySummary({ data }: { data: ReportResponse }) {
  const { t, i18n } = useTranslation('report');
  const periodLabel = usePeriodLabel();
  const { filters, hidden, totals } = data;
  const name = filters.target?.label;
  // Past the short retention the ordinary lookups and the filter lists'
  // blocks are gone part of the way through: a share would mislead.
  const partial = data.retention !== null && (filters.show_routine || filters.show_native_blocks);
  const share =
    partial || totals.blocked === 0 ? '' : t('summary.share', { pct: totals.blocked_pct });
  const kind = totals.total === 0 ? 'none' : filters.status || 'all';
  const left = [
    hidden.routine > 0 &&
      t('summary.hidden_routine', {
        count: hidden.routine,
        formatted: formatNumber(hidden.routine),
      }),
    hidden.native_blocks > 0 &&
      t('summary.hidden_native', {
        count: hidden.native_blocks,
        formatted: formatNumber(hidden.native_blocks),
      }),
  ].filter((what) => what !== false);

  return (
    <div>
      <Typography>
        {t(`summary.${kind}${name ? '_for' : ''}`, {
          count: totals.total,
          period: periodLabel(filters.period),
          name,
          total: formatNumber(totals.total),
          blocked: formatNumber(totals.blocked),
          share,
        })}
      </Typography>
      <Hint>
        {totals.total > 0 && <>{t('summary.counting')} </>}
        {left.length > 0 &&
          t('summary.hidden', { what: new Intl.ListFormat(i18n.language).format(left) })}
      </Hint>
    </div>
  );
}
