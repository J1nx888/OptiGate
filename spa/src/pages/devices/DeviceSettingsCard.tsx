import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { type DeviceDetail, devicesApi, type DeviceUpdate } from '@/api/endpoints/devices';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

import { AssignmentPicker } from './AssignmentPicker';
import { DEVICE_INVALIDATE } from './shared';
import { useAskCertificate } from './useAskCertificate';

/** A device's name, who it belongs to, and how it is filtered.
 *  Saves only what was changed here. */
export function DeviceSettingsCard({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const askCertificate = useAskCertificate();
  const d = data.device;
  const form = useForm<DeviceUpdate>({
    values: {
      label: d.label ?? '',
      assignment: data.assignment,
      bump_enabled: d.bump_enabled,
      bypass_login: d.bypass_login,
    },
    // A newer answer shows in every field but the ones being changed.
    resetOptions: { keepDirtyValues: true },
  });
  const { dirtyFields } = form.formState;
  const save = useActionMutation({ mutationFn: devicesApi.update, invalidate: DEVICE_INVALIDATE });
  return (
    <SectionCard title={t('detail.settings_title')}>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('detail.settings_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate(
              {
                id: d.id,
                ...(dirtyFields.label && { label: v.label }),
                ...(dirtyFields.assignment && { assignment: v.assignment }),
                ...(dirtyFields.bump_enabled && { bump_enabled: v.bump_enabled }),
                ...(dirtyFields.bypass_login && { bypass_login: v.bypass_login }),
              },
              {
                onSuccess: () => {
                  form.reset(v, { keepDirtyValues: false });
                },
              },
            );
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="label"
          size="small"
          label={t('add.label')}
          placeholder={t('add.label_placeholder')}
          sx={{ maxWidth: 360 }}
        />
        <Controller
          control={form.control}
          name="assignment"
          render={({ field }) => (
            <AssignmentPicker
              options={data.assignment_options}
              value={field.value}
              onChange={(next) => {
                field.onChange(next ?? '');
              }}
            />
          )}
        />
        <Controller
          control={form.control}
          name="bump_enabled"
          render={({ field }) => (
            <FormControlLabel
              label={t('pages.label')}
              control={
                <Checkbox
                  checked={field.value}
                  onChange={async (e) => {
                    const checked = e.target.checked;
                    if (checked && !(await askCertificate())) return;
                    field.onChange(checked);
                  }}
                />
              }
            />
          )}
        />
        <RhfCheckbox control={form.control} name="bypass_login" label={t('signing.label')} />
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('detail.save')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('detail.hint')}</Hint>
    </SectionCard>
  );
}
