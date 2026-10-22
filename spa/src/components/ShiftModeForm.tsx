import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import type { QueryKey } from '@tanstack/react-query';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { type OverrideInput, overridesApi } from '@/api/endpoints/overrides';
import { useActionMutation } from '@/hooks/useActionMutation';

import { EntityPicker, type PickerOption } from './EntityPicker';

import { Hint } from './SectionCard';

const QUICK = [
  { key: '30m', minutes: 30 },
  { key: '1h', minutes: 60 },
  { key: '2h', minutes: 120 },
  { key: '4h', minutes: 240 },
  { key: 'rest_of_day', minutes: 1440 },
] as const;

interface FormValues {
  schedule_id: number | '';
  duration_minutes: number;
  until_time: string;
}

interface Props {
  /** "user:5" / "group:2" / "device:7"; omit to let the admin pick one
   *  from `targetOptions` (the Schedules page). */
  target?: string;
  targetOptions?: PickerOption<string>[];
  schedules: { id: number; name: string }[];
  invalidate: QueryKey[];
}

/** "Shift mode now": force one schedule active for a while. Precedence is
 *  the legacy one: "until it starts on its own" wins over an end time,
 *  which wins over the minutes. */
export function ShiftModeForm({ target, targetOptions, schedules, invalidate }: Props) {
  const { t } = useTranslation('schedules');
  const [picked, setPicked] = useState<string | null>(null);
  const [whoMissing, setWhoMissing] = useState(false);
  const chosen = target ?? picked;
  const { control, handleSubmit, setValue } = useForm<FormValues>({
    defaultValues: { schedule_id: schedules[0]?.id ?? '', duration_minutes: 120, until_time: '' },
  });
  const shift = useActionMutation({ mutationFn: overridesApi.create, invalidate });

  const submit = (untilStart: boolean) =>
    handleSubmit((v) => {
      if (v.schedule_id === '') return;
      if (!chosen) {
        setWhoMissing(true);
        return;
      }
      const end: Partial<OverrideInput> = untilStart
        ? { until_start: true }
        : v.until_time
          ? { until_time: v.until_time }
          : { duration_minutes: v.duration_minutes };
      shift.mutate({ schedule_id: v.schedule_id, target: chosen, ...end });
    });

  return (
    <Stack component="form" spacing={1.5} noValidate onSubmit={(e) => void submit(false)(e)}>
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
        <Controller
          name="schedule_id"
          control={control}
          render={({ field: { ref, ...field } }) => (
            <TextField
              select
              label={t('shift.schedule')}
              {...field}
              inputRef={ref}
              sx={{ minWidth: 200 }}
            >
              {schedules.map((s) => (
                <MenuItem key={s.id} value={s.id}>
                  {s.name}
                </MenuItem>
              ))}
            </TextField>
          )}
        />
        <Controller
          name="duration_minutes"
          control={control}
          render={({ field: { ref, ...field } }) => (
            <TextField
              type="number"
              label={t('shift.minutes')}
              {...field}
              inputRef={ref}
              onChange={(e) => {
                field.onChange(Number(e.target.value));
              }}
              slotProps={{ htmlInput: { min: 1, max: 1440 } }}
              sx={{ width: 130 }}
            />
          )}
        />
        <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap' }}>
          {QUICK.map((q) => (
            <Button
              key={q.key}
              size="small"
              onClick={() => {
                setValue('duration_minutes', q.minutes);
                setValue('until_time', '');
              }}
            >
              {t(`shift.quick.${q.key}`)}
            </Button>
          ))}
        </Stack>
        <Controller
          name="until_time"
          control={control}
          render={({ field: { ref, ...field } }) => (
            <TextField
              type="time"
              label={t('shift.until')}
              title={t('shift.until_title')}
              {...field}
              inputRef={ref}
              slotProps={{ inputLabel: { shrink: true } }}
            />
          )}
        />
      </Stack>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button type="submit" variant="contained" disabled={shift.isPending}>
          {t('shift.submit')}
        </Button>
        <Button
          title={t('shift.until_start_title')}
          disabled={shift.isPending}
          onClick={() => void submit(true)()}
        >
          {t('shift.until_start')}
        </Button>
      </Stack>
      <Hint>{t('shift.priority_hint')}</Hint>
    </Stack>
  );
}
