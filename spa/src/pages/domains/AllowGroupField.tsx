import Autocomplete from '@mui/material/Autocomplete';
import TextField from '@mui/material/TextField';
import { type Control, Controller } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { useAllowlistGroupNamesQuery } from '@/api/endpoints/allowlist';

import type { SiteFields } from './shared';

const NAME_MAX_LENGTH = 80;

/** The group of always-allowed sites a new one goes in: one that exists, or
 *  a new name. */
export function AllowGroupField({ control }: { control: Control<SiteFields> }) {
  const { t } = useTranslation('domains');
  const names = useAllowlistGroupNamesQuery();
  return (
    <Controller
      name="group"
      control={control}
      render={({ field, fieldState }) => (
        <Autocomplete
          freeSolo
          options={names.data ?? []}
          inputValue={field.value}
          onInputChange={(_e, value) => {
            field.onChange(value);
          }}
          sx={{ minWidth: 240 }}
          renderInput={(params) => (
            <TextField
              {...params}
              size="small"
              label={t('always_allow.group')}
              placeholder={t('always_allow.group_placeholder')}
              error={fieldState.invalid}
              helperText={fieldState.error?.message}
              slotProps={{
                ...params.slotProps,
                htmlInput: { ...params.slotProps.htmlInput, maxLength: NAME_MAX_LENGTH },
              }}
            />
          )}
        />
      )}
    />
  );
}
