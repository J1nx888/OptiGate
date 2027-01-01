import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { BarChart } from '@mui/x-charts/BarChart';
import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import type { ApiCallProblem } from '@/api/endpoints/curated';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { formatNumber } from '@/i18n/formatNumber';

import type { CuratedText } from './text';

const STACK = 'units';

/** What the usage card needs from the API, whatever the service counts. */
export interface UsageBase<P extends string> {
  by_purpose: Record<P, number>;
  history: ({ day: string } & Record<P, number>)[];
  last_error: ApiCallProblem | null;
}

/** The API usage card: the integration's own allowance (`head`), then
 *  today's use by purpose, the last days as a stacked chart, the last
 *  problem, and `footer`. */
export function UsageFrame<P extends string, U extends UsageBase<P>>({
  text,
  query,
  purposes,
  label,
  color,
  head,
  footer,
}: {
  text: CuratedText;
  query: UseQueryResult<U>;
  purposes: readonly P[];
  label: (purpose: P) => string;
  color: (purpose: P) => string;
  head: (usage: U) => ReactNode;
  footer?: ReactNode;
}) {
  return (
    <SectionCard title={text('usage.title')}>
      <QueryState query={query}>
        {(u) => (
          <Stack spacing={2}>
            {head(u)}
            <Typography variant="body2">
              {purposes.map((p) => label(p) + `: ${formatNumber(u.by_purpose[p])}`).join(' · ')}
            </Typography>
            <BarChart
              height={220}
              xAxis={[{ scaleType: 'band', data: u.history.map((d) => d.day.slice(5)) }]}
              series={purposes.map((p) => ({
                label: label(p),
                data: u.history.map((d) => d[p]),
                stack: STACK,
                color: color(p),
              }))}
            />
            {u.last_error && (
              <Hint>
                {text('usage.last_error', {
                  outcome: u.last_error.outcome,
                  method: u.last_error.method,
                })}{' '}
                <Timestamp value={u.last_error.ts} />
              </Hint>
            )}
            {footer}
          </Stack>
        )}
      </QueryState>
    </SectionCard>
  );
}
