import { useLocation, useNavigate, useSearchParams } from 'react-router';

import type { ReportFilters, ReportParams, ReportStatus } from '@/api/endpoints/report';
import type { TimePeriod } from '@/api/types';
import {
  CUSTOM_RANGE,
  type PeriodChoice,
  periodChoiceOf,
  periodSearch,
} from '@/components/timeRange';

// What to show lives in the address, so a link or a reload comes back to it.

const PARAM_NAMES = [
  'target',
  // Old links: a person by login name, and a length of time in days.
  'user',
  'status',
  'range',
  'from',
  'to',
  'days',
  'show_routine',
  'show_native_blocks',
] as const satisfies (keyof ReportParams)[];

export function useActivityParams(): ReportParams {
  const [search] = useSearchParams();
  return Object.fromEntries(
    PARAM_NAMES.map((name) => [name, search.get(name) ?? '']),
  ) as unknown as ReportParams;
}

export interface ActivityChoice {
  target: string;
  status: ReportStatus;
  period: PeriodChoice;
  routine: boolean;
  native: boolean;
}

/** What is chosen, as the server read it. Dates of one's own stay as they
 *  are in the address: the server cuts an end still to come to now, which is
 *  another one every minute. */
export function choiceOf(filters: ReportFilters, { from, to }: ReportParams): ActivityChoice {
  const period = periodChoiceOf(filters.period);

  return {
    target: filters.target?.target ?? '',
    status: filters.status,
    period: period.range === CUSTOM_RANGE ? { ...period, from, to } : period,
    routine: filters.show_routine,
    native: filters.show_native_blocks,
  };
}

/** What was just chosen, until the server has answered. */
export function choiceInAddress(params: ReportParams, period: TimePeriod): ActivityChoice {
  const range = params.from || params.to ? CUSTOM_RANGE : period.default;
  return {
    target: params.target,
    status: params.status === 'blocked' || params.status === 'allowed' ? params.status : '',
    period: { range: params.range || range, from: params.from, to: params.to },
    routine: params.show_routine !== '',
    native: params.show_native_blocks !== '',
  };
}

/** Puts a choice in the address, or none; the open tab stays, whether it is
 *  named in the address or by a #hash. */
export function useChoose(): (choice: ActivityChoice | null, period: TimePeriod) => void {
  const navigate = useNavigate();
  const { hash } = useLocation();
  const [search] = useSearchParams();

  return (choice, period) => {
    const next = new URLSearchParams(search);
    PARAM_NAMES.forEach((name) => {
      next.delete(name);
    });
    const values = choice && {
      target: choice.target,
      status: choice.status,
      ...periodSearch(choice.period, period),
      show_routine: choice.routine ? '1' : '',
      show_native_blocks: choice.native ? '1' : '',
    };
    Object.entries(values ?? {}).forEach(([name, value]) => {
      if (value) next.set(name, value);
    });
    void navigate({ search: next.toString(), hash });
  };
}
