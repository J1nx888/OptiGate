import MenuItem from '@mui/material/MenuItem';
import TextField from '@mui/material/TextField';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import type { TimePeriod } from '@/api/types';
import { zoneAbbreviation } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { CUSTOM_RANGE, isPreset, type PeriodChoice, periodProblem } from './timeRange';

/** A period select with the presets and a custom range, whose start and
 *  end are entered in the household zone (internal #254). Shared by any page
 *  with a time range; the page owns the state and the Apply button. */
export function TimeRangePicker({
  period,
  value,
  onChange,
}: {
  period: TimePeriod;
  value: PeriodChoice;
  onChange: (next: PeriodChoice) => void;
}) {
  const { t } = useTranslation();
  const zone = useHouseholdZone();
  const problem = periodProblem(value, period, zone);
  const abbreviation = zoneAbbreviation(zone);
  const now = DateTime.now().setZone(zone).toFormat("yyyy-MM-dd'T'HH:mm");
  const dateField = (which: 'from' | 'to', helperText?: string) => (
    <TextField
      type="datetime-local"
      label={t(`time_range.${which}`, { zone: abbreviation })}
      value={value[which]}
      onChange={(e) => {
        onChange({ ...value, [which]: e.target.value });
      }}
      error={problem !== null}
      helperText={helperText}
      // Only the start can't be in the future: an end after now counts up
      // to now (periodProblem), so the browser mustn't refuse it (internal #463).
      slotProps={{ inputLabel: { shrink: true }, htmlInput: which === 'from' ? { max: now } : {} }}
      sx={{ minWidth: 220 }}
    />
  );
  return (
    <>
      <TextField
        select
        label={t('time_range.label')}
        value={value.range}
        onChange={(e) => {
          onChange({ ...value, range: e.target.value });
        }}
        sx={{ minWidth: 180 }}
      >
        {period.presets.filter(isPreset).map((key) => (
          <MenuItem key={key} value={key}>
            {t(`time_range.presets.${key}`)}
          </MenuItem>
        ))}
        <MenuItem value={CUSTOM_RANGE}>{t('time_range.custom')}</MenuItem>
      </TextField>
      {value.range === CUSTOM_RANGE && (
        <>
          {dateField('from')}
          {dateField(
            'to',
            problem === null
              ? undefined
              : t(`time_range.problems.${problem}`, { count: period.max_custom_days }),
          )}
        </>
      )}
    </>
  );
}
