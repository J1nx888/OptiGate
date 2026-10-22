import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Grid from '@mui/material/Grid';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { useEntityLookups } from '@/api/endpoints/lookups';
import type { AccessSelection } from '@/api/types';

import { EntityPicker } from './EntityPicker';
import { Hint } from './SectionCard';

interface AccessSelectorProps {
  value: AccessSelection;
  onChange: (value: AccessSelection) => void;
  /** allow: Domains / Always Allow ("Everyone"). block: Categories /
   *  Schedules ("Block for Everyone") -- the opposite polarity. */
  variant: 'allow' | 'block';
  /** Categories over the scoping threshold can only be Everyone. */
  everyoneOnly?: boolean;
}

/** The "Everyone + users + groups + devices" selection (legacy
 *  ACCESS_SELECTS / BLOCK_ACCESS_SELECTS). Inside React Hook Form, use a
 *  Controller: render={({ field }) => <AccessSelector variant="allow"
 *  value={field.value} onChange={field.onChange} />}. EMPTY_ACCESS is in
 *  accessSelection.ts. */
export function AccessSelector({
  value,
  onChange,
  variant,
  everyoneOnly = false,
}: AccessSelectorProps) {
  const { t } = useTranslation();
  const lookups = useEntityLookups();
  const set = (patch: Partial<AccessSelection>) => {
    onChange({ ...value, ...patch });
  };

  return (
    <Stack spacing={1.5}>
      <FormControlLabel
        control={
          <Checkbox
            checked={value.is_global}
            onChange={(e) => {
              set({ is_global: e.target.checked });
            }}
          />
        }
        label={variant === 'allow' ? t('access.everyone') : t('access.block_everyone')}
      />
      {!everyoneOnly && (
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, md: 4 }}>
            <EntityPicker
              multiple
              label={t('access.users')}
              placeholder={t('access.search_users')}
              emptyText={t('access.no_users')}
              options={lookups.data?.users ?? []}
              loading={lookups.isPending}
              value={value.user_ids}
              onChange={(user_ids) => {
                set({ user_ids });
              }}
            />
          </Grid>
          <Grid size={{ xs: 12, md: 4 }}>
            <EntityPicker
              multiple
              label={t('access.groups')}
              placeholder={t('access.search_groups')}
              emptyText={t('access.no_groups')}
              options={lookups.data?.groups ?? []}
              loading={lookups.isPending}
              value={value.group_ids}
              onChange={(group_ids) => {
                set({ group_ids });
              }}
            />
          </Grid>
          <Grid size={{ xs: 12, md: 4 }}>
            <EntityPicker
              multiple
              label={t('access.devices')}
              placeholder={t('access.search_devices')}
              emptyText={t('access.no_devices')}
              options={lookups.data?.devices ?? []}
              loading={lookups.isPending}
              value={value.device_ids}
              onChange={(device_ids) => {
                set({ device_ids });
              }}
            />
          </Grid>
        </Grid>
      )}
      <Hint>{variant === 'allow' ? t('access.hint_allow') : t('access.hint_block')}</Hint>
    </Stack>
  );
}
