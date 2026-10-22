import TextField, { type TextFieldProps } from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import { useTimeZones } from '@/api/endpoints/lookups';

/** The server's time zone list as a native select (a few hundred entries;
 *  native keeps it fast and type-to-jump works). */
export function TimeZoneSelect(props: Omit<TextFieldProps, 'select' | 'children'>) {
  const { t } = useTranslation('schedules');
  const zones = useTimeZones();
  const current = typeof props.value === 'string' ? props.value : '';
  const items = zones.data ?? (current ? [current] : []);
  return (
    <TextField
      select
      size="small"
      label={t('fields.time_zone')}
      {...props}
      slotProps={{ ...props.slotProps, select: { native: true } }}
    >
      {items.map((zone) => (
        <option key={zone} value={zone}>
          {zone}
        </option>
      ))}
    </TextField>
  );
}
