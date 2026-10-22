import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { Info } from 'luxon';
import { type Control, Controller, useFieldArray } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import type { WindowInput } from '@/api/endpoints/schedules';
import type { DayCode } from '@/api/endpoints/users';

const DAY_CODES: readonly DayCode[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const MAX_WINDOWS = 20;

export interface WindowsForm {
  windows: WindowInput[];
}

/** A schedule's time windows (internal #29): one row of days + start/end each,
 *  "Add another time window" for more (at most 20, at least one). */
export function WindowEditor<T extends WindowsForm>({
  control,
  error,
}: {
  control: Control<T>;
  /** A server field error for "windows". */
  error?: string;
}) {
  const { t } = useTranslation('schedules');
  const dayNames = Info.weekdays('short');
  const c = control as unknown as Control<WindowsForm>;
  const { fields, append, remove } = useFieldArray({ control: c, name: 'windows' });

  return (
    <Stack spacing={1.5}>
      <Typography variant="subtitle2" component="h3">
        {t('window.title')}
      </Typography>
      {fields.map((field, index) => (
        <Stack
          key={field.id}
          role="group"
          aria-label={t('window.row', { n: index + 1 })}
          direction={{ xs: 'column', md: 'row' }}
          spacing={1}
          sx={{ alignItems: { md: 'center' } }}
        >
          <Controller
            control={c}
            name={`windows.${index}.days`}
            render={({ field: days }) => (
              <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap' }}>
                {DAY_CODES.map((code, i) => (
                  <FormControlLabel
                    key={code}
                    label={dayNames[i] ?? code}
                    sx={{ mr: 1 }}
                    control={
                      <Checkbox
                        size="small"
                        checked={days.value.includes(code)}
                        onChange={(e) => {
                          days.onChange(
                            e.target.checked
                              ? [...days.value, code]
                              : days.value.filter((d) => d !== code),
                          );
                        }}
                      />
                    }
                  />
                ))}
              </Stack>
            )}
          />
          <Controller
            control={c}
            name={`windows.${index}.start_time`}
            render={({ field: { ref, ...f } }) => (
              <TextField
                type="time"
                size="small"
                label={t('window.starts')}
                {...f}
                inputRef={ref}
                slotProps={{ inputLabel: { shrink: true } }}
              />
            )}
          />
          <Controller
            control={c}
            name={`windows.${index}.end_time`}
            render={({ field: { ref, ...f } }) => (
              <TextField
                type="time"
                size="small"
                label={t('window.ends')}
                {...f}
                inputRef={ref}
                slotProps={{ inputLabel: { shrink: true } }}
              />
            )}
          />
          <Button
            size="small"
            disabled={fields.length === 1}
            onClick={() => {
              remove(index);
            }}
          >
            {t('window.remove')}
          </Button>
        </Stack>
      ))}
      <Button
        size="small"
        sx={{ alignSelf: 'flex-start' }}
        disabled={fields.length >= MAX_WINDOWS}
        onClick={() => {
          append({ days: [], start_time: '', end_time: '' });
        }}
      >
        {t('window.add')}
      </Button>
      {error && (
        <Typography role="alert" variant="body2" color="error">
          {error}
        </Typography>
      )}
    </Stack>
  );
}
