import Alert from '@mui/material/Alert';
import { Trans, useTranslation } from 'react-i18next';

import { type ReportResponse, useReportQuery } from '@/api/endpoints/report';
import { PageTabs } from '@/components/PageTabs';
import { QueryState } from '@/components/QueryState';
import { SectionCard } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useServerText } from '@/i18n/useServerText';

import { choiceInAddress, choiceOf, useActivityParams, useChoose } from './activityAddress';
import { ActivityChart } from './ActivityChart';
import { ActivityFilters } from './ActivityFilters';
import { ActivitySummary } from './ActivitySummary';
import { BehindTheScenes, LOOKUPS_ANCHOR } from './BehindTheScenes';
import { MostVisited } from './MostVisited';
import { useApprove } from './useApprove';
import { WhatHappened } from './WhatHappened';
import { WidenDialog } from './WidenDialog';

const TAB = { happened: 'happened', visited: 'visited', lookups: 'lookups' } as const;

export function ActivityPage() {
  const { t } = useTranslation('report');
  const params = useActivityParams();
  const query = useReportQuery(params);
  const choose = useChoose();
  const { approve, pending, widen, closeWiden } = useApprove();
  const answers = { approve, busy: pending };
  return (
    <>
      <QueryState query={query}>
        {(data) => {
          const { filters } = data;
          return (
            <>
              {data.resolver_error && <ResolverErrorBanner error={data.resolver_error} />}
              <PeriodNotices data={data} />
              <SectionCard title={t('filter.title')}>
                <ActivityFilters
                  filters={filters}
                  choice={
                    query.isPlaceholderData
                      ? choiceInAddress(params, filters.period)
                      : choiceOf(filters, params)
                  }
                  onChoose={(choice) => {
                    choose(choice, filters.period);
                  }}
                />
                <ActivitySummary data={data} />
                {data.totals.total > 0 && (
                  <ActivityChart bars={data.bars} unit={filters.period.unit} />
                )}
              </SectionCard>
              <PageTabs
                label={t('tabs.label')}
                tabs={[
                  {
                    id: TAB.happened,
                    label: t('tabs.happened'),
                    content: (
                      <WhatHappened
                        rows={data.rows}
                        total={data.row_total}
                        params={params}
                        answers={answers}
                      />
                    ),
                  },
                  {
                    id: TAB.visited,
                    label: t('tabs.visited'),
                    content: <MostVisited sites={data.top_sites} answers={answers} />,
                  },
                  {
                    id: TAB.lookups,
                    label: t('tabs.lookups'),
                    anchors: [LOOKUPS_ANCHOR],
                    content: <BehindTheScenes params={params} period={filters.period} />,
                  },
                ]}
              />
            </>
          );
        }}
      </QueryState>
      {widen && (
        <WidenDialog
          widen={widen}
          busy={pending}
          onClose={closeWiden}
          onConfirm={() => {
            approve({ ...widen.input, widen_to: widen.offer.parent });
          }}
        />
      )}
    </>
  );
}

function ResolverErrorBanner({ error }: { error: string }) {
  const { t } = useTranslation('report');
  return (
    <Alert severity="error" sx={{ mb: 2 }}>
      <Trans t={t} i18nKey="resolver_error" values={{ error }} components={{ code: <code /> }} />
    </Alert>
  );
}

/** Why chosen dates were not used, and where the period reaches back past
 *  what is still kept (internal #254). */
function PeriodNotices({ data }: { data: ReportResponse }) {
  const { t } = useTranslation('report');
  const serverText = useServerText();
  const zone = useHouseholdZone();
  const { error } = data.filters.period;
  const { retention } = data;
  return (
    <>
      {error && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          {serverText(error)} {t('period.showing_default')}
        </Alert>
      )}
      {retention && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {t('period.short_retention', {
            count: retention.short_days,
            when: formatTimestamp(retention.short_from, zone),
          })}
          {retention.kept_from && (
            <>
              {' '}
              {t('period.long_retention', {
                count: retention.kept_days,
                when: formatTimestamp(retention.kept_from, zone),
              })}
            </>
          )}
        </Alert>
      )}
    </>
  );
}
