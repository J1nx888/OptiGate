import { DateTime } from 'luxon';
import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import type { ChartBar, PeriodUnit, TimePeriod } from '@/api/types';
import { differentDays, formatBarStart, formatSpan } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

// The period a page shows, as TimeRangePicker edits it (internal #254).

export const CUSTOM_RANGE = 'custom';

const PRESETS = ['today', '1h', '24h', '3d', '7d', '14d', '30d'] as const;
type Preset = (typeof PRESETS)[number];

export function isPreset(key: string): key is Preset {
  return (PRESETS as readonly string[]).includes(key);
}

/** What the picker holds: a preset key, or "custom" with `from` and `to`
 *  as wall-clock times in the household zone ("2026-10-09T09:00"). */
export interface PeriodChoice {
  range: string;
  from: string;
  to: string;
}

export function periodChoiceOf(period: TimePeriod): PeriodChoice {
  return { range: period.range, from: period.from, to: period.to };
}

/** The URL parameters for a choice: none for the default preset, and
 *  `from` and `to` only for a custom range (services/time_range.py). */
export function periodSearch(choice: PeriodChoice, period: TimePeriod): PeriodChoice {
  if (choice.range === CUSTOM_RANGE) return choice;
  return { range: choice.range === period.default ? '' : choice.range, from: '', to: '' };
}

export type PeriodProblem = 'missing' | 'future' | 'order' | 'too_long';

/** The server's checks on a custom range, so the form can say what is
 *  wrong before it is sent. An end in the future is fine: it is cut to now. */
export function periodProblem(
  choice: PeriodChoice,
  period: TimePeriod,
  zone: string,
  now: DateTime = DateTime.now(),
): PeriodProblem | null {
  if (choice.range !== CUSTOM_RANGE) return null;
  const start = DateTime.fromISO(choice.from, { zone });
  const end = DateTime.fromISO(choice.to, { zone });
  if (!start.isValid || !end.isValid) return 'missing';
  if (start >= now) return 'future';
  const until = end > now ? now : end;
  if (start >= until) return 'order';
  if (until.diff(start, 'days').days > period.max_custom_days) return 'too_long';
  return null;
}

/** "Last 24 hours", or a custom range's own start and end. */
export function usePeriodLabel() {
  const { t } = useTranslation();
  const zone = useHouseholdZone();
  return useCallback(
    (period: TimePeriod) =>
      isPreset(period.range)
        ? t(`time_range.presets.${period.range}`)
        : formatSpan(period.start, period.end, zone),
    [t, zone],
  );
}

/** The x axis of a chart over a period: one value per bar, named by its
 *  start on the household's clock, and in the tooltip by its start and
 *  end, so a partial bar shows what it covers. */
export function useBarAxis(bars: ChartBar[], unit: PeriodUnit) {
  const zone = useHouseholdZone();
  const withDate =
    unit !== 'day' &&
    bars.length > 0 &&
    differentDays(bars[0]?.start ?? '', bars.at(-1)?.start ?? '', zone);
  const byStart = new Map(bars.map((bar) => [bar.start, bar]));
  return {
    data: bars.map((bar) => bar.start),
    valueFormatter: (start: string, context: { location: string }) => {
      const bar = byStart.get(start);
      if (context.location === 'tick' || !bar) return formatBarStart(start, unit, zone, withDate);
      return formatSpan(bar.start, bar.end, zone);
    },
  };
}
