import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import type { QueryKey } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type OverrideInput, overridesApi } from '@/api/endpoints/overrides';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useNow } from '@/hooks/useNow';

import { EntityPicker, type PickerOption } from './EntityPicker';

import { Hint } from './SectionCard';
import { DEFAULT_END, QUICK_ENDS, ShiftEnd } from './shiftEnd';

const CLOCK_REFRESH_MS = 5_000;

interface Props {
  /** "user:5" / "group:2" / "device:7"; omit to let the admin pick one
   *  from `targetOptions` (the Schedules page). */
  target?: string;
  targetOptions?: PickerOption<string>[];
  schedules: { id: number; name: string }[];
  invalidate: QueryKey[];
}

/** Puts someone on a different schedule for now. "Until it next starts by
 *  itself" uses neither the minutes nor the end time. */
export function ShiftModeForm({ target, targetOptions, schedules, invalidate }: Props) {
  const { t } = useTranslation('schedules');
  const [picked, setPicked] = useState<string | null>(null);
  const [whoMissing, setWhoMissing] = useState(false);
  const chosen = target ?? picked;
  const [pickedSchedule, setPickedSchedule] = useState<number>();
  // One deleted meanwhile gives way to the first.
  const scheduleId = (schedules.find((s) => s.id === pickedSchedule) ?? schedules[0])?.id;
  const [end, setEnd] = useState(DEFAULT_END);
  const zone = useHouseholdZone();
  const now = useNow(CLOCK_REFRESH_MS);
  const shift = useActionMutation({ mutationFn: overridesApi.create, invalidate });

  const submit = (ends: Omit<OverrideInput, 'schedule_id' | 'target'>) => {
    if (scheduleId === undefined) return;
    if (!chosen) {
      setWhoMissing(true);
      return;
    }
    shift.mutate({ schedule_id: scheduleId, target: chosen, ...ends });
  };

  return (
    <Stack
      component="form"
      spacing={1.5}
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        submit(end.input());
      }}
    >
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
      >
        {targetOptions && (
          <div style={{ minWidth: 240 }}>
            <EntityPicker<string>
              label={t('shift_card.who')}
              placeholder={t('shift_card.who_placeholder')}
              emptyText={t('shift_card.who_empty')}
              options={targetOptions}
              value={picked}
              onChange={(next) => {
                setPicked(next);
                setWhoMissing(false);
              }}
            />
            {whoMissing && (
              <Hint role="alert" color="error">
                {t('shift.who_required')}
              </Hint>
            )}
          </div>
        )}
        <TextField
          select
          label={t('shift.schedule')}
          value={scheduleId ?? ''}
          onChange={(e) => {
            setPickedSchedule(Number(e.target.value));
          }}
          sx={{ minWidth: 200 }}
        >
          {schedules.map((s) => (
            <MenuItem key={s.id} value={s.id}>
              {s.name}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          type="number"
          label={t('shift.minutes')}
          value={end.minutes}
          onChange={(e) => {
            setEnd(ShiftEnd.after(e.target.value));
          }}
          slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: 1, max: 1440 } }}
          sx={{ width: 130 }}
        />
        <ToggleButtonGroup
          exclusive
          size="small"
          value={QUICK_ENDS.find((q) => q.end.matches(end))?.key ?? null}
          aria-label={t('shift.quick_aria')}
          onChange={(_e, key: string | null) => {
            const quick = QUICK_ENDS.find((q) => q.key === key);
            if (quick) setEnd(quick.end);
          }}
        >
          {QUICK_ENDS.map((q) => (
            <ToggleButton key={q.key} value={q.key}>
              {t(`shift.quick.${q.key}`)}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>
        <TextField
          type="time"
          label={t('shift.until')}
          title={t('shift.until_title')}
          value={end.clock(now, zone)}
          onChange={(e) => {
            setEnd(ShiftEnd.at(e.target.value));
          }}
          slotProps={{ inputLabel: { shrink: true } }}
        />
      </Stack>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button type="submit" variant="contained" disabled={shift.isPending}>
          {t('shift.submit')}
        </Button>
        <Button
          title={t('shift.until_start_title')}
          disabled={shift.isPending}
          onClick={() => {
            submit({ until_start: true });
          }}
        >
          {t('shift.until_start')}
        </Button>
      </Stack>
      <Hint>{t('shift.priority_hint')}</Hint>
    </Stack>
  );
}
