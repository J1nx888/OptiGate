import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Collapse from '@mui/material/Collapse';
import FormControlLabel from '@mui/material/FormControlLabel';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { ReportFilters, ReportStatus } from '@/api/endpoints/report';
import type { TimePeriod } from '@/api/types';
import { EntityPicker } from '@/components/EntityPicker';
import { Hint } from '@/components/SectionCard';
import { CUSTOM_RANGE, type PeriodChoice, periodProblem } from '@/components/timeRange';
import { TimeRangePicker } from '@/components/TimeRangePicker';
import { useTargetOptions } from '@/components/useTargetOptions';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import type { ActivityChoice } from './activityAddress';

const STATUSES = ['', 'blocked', 'allowed'] as const satisfies ReportStatus[];

/** Who, when, blocked or allowed, and the two switches. Each choice counts
 *  at once; only dates of one's own wait for a button. */
export function ActivityFilters({
  filters,
  choice,
  onChoose,
}: {
  /** The server's last answer. */
  filters: ReportFilters;
  choice: ActivityChoice;
  onChoose: (next: ActivityChoice | null) => void;
}) {
  const { t } = useTranslation('report');
  const moreId = useId();
  const [more, setMore] = useState(choice.routine || choice.native);
  const { options, loading } = useTargetOptions(t('filter.all'));
  // Until the lookups load, keep the server's label for who is chosen.
  if (filters.target && !options.some((option) => option.id === filters.target?.target)) {
    options.push({ id: filters.target.target, label: filters.target.label });
  }
  const { range, from, to } = choice.period;

  return (
    <Stack role="group" aria-label={t('filter.title')} spacing={1}>
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        useFlexGap
        sx={{ gap: 1, alignItems: { md: 'center' }, flexWrap: 'wrap' }}
      >
        <div style={{ minWidth: 220, flex: 1, maxWidth: 360 }}>
          <EntityPicker
            label={t('filter.who')}
            placeholder={t('filter.all')}
            options={options}
            loading={loading}
            value={choice.target}
            onChange={(target) => {
              onChoose({ ...choice, target: target ?? '' });
            }}
          />
        </div>
        <PeriodPart
          // What is typed belongs to the dates it started from.
          key={`${range}|${range === CUSTOM_RANGE ? from + to : ''}`}
          period={filters.period}
          chosen={choice.period}
          onChoose={(period) => {
            onChoose({ ...choice, period });
          }}
        />
        <TextField
          select
          label={t('filter.status')}
          value={choice.status}
          onChange={(event) => {
            onChoose({ ...choice, status: event.target.value as ReportStatus });
          }}
          slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}
          sx={{ minWidth: 190 }}
        >
          {STATUSES.map((status) => (
            <MenuItem key={status} value={status}>
              {t(`filter.status_${status || 'all'}`)}
            </MenuItem>
          ))}
        </TextField>
        <Button
          aria-expanded={more}
          aria-controls={moreId}
          onClick={() => {
            setMore(!more);
          }}
        >
          {t('filter.more')}
        </Button>
        {!filters.is_default && (
          <Button
            onClick={() => {
              onChoose(null);
            }}
          >
            {t('filter.clear')}
          </Button>
        )}
      </Stack>
      <Collapse in={more} id={moreId}>
        <FormControlLabel
          control={
            <Checkbox
              checked={choice.routine}
              onChange={(event) => {
                onChoose({ ...choice, routine: event.target.checked });
              }}
            />
          }
          label={t('filter.show_routine')}
        />
        <FormControlLabel
          control={
            <Checkbox
              checked={choice.native}
              onChange={(event) => {
                onChoose({ ...choice, native: event.target.checked });
              }}
            />
          }
          label={t('filter.show_native_blocks')}
        />
        <Hint>{t('filter.hint')}</Hint>
      </Collapse>
    </Stack>
  );
}

function PeriodPart({
  period,
  chosen,
  onChoose,
}: {
  period: TimePeriod;
  chosen: PeriodChoice;
  onChoose: (next: PeriodChoice) => void;
}) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const [typed, setTyped] = useState<PeriodChoice | null>(null);
  return (
    <>
      <TimeRangePicker
        period={period}
        value={typed ?? chosen}
        onChange={(next) => {
          if (next.range === CUSTOM_RANGE) setTyped(next);
          else {
            setTyped(null);
            onChoose(next);
          }
        }}
      />
      {typed && (
        <Button
          variant="contained"
          // The picker says what is wrong with the dates.
          disabled={periodProblem(typed, period, zone) !== null}
          onClick={() => {
            setTyped(null);
            onChoose(typed);
          }}
        >
          {t('filter.show_dates')}
        </Button>
      )}
    </>
  );
}
