import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { type AssignmentOption, devicesApi } from '@/api/endpoints/devices';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useUnsavedText } from '@/components/unsavedText';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { AssignmentPicker } from './AssignmentPicker';
import { DEVICE_INVALIDATE } from './shared';

interface NewDevice {
  mac_address: string;
  label: string;
  assignment: string | null;
}

/** Adds a device before it is ever on the network, by its MAC address. It
 *  goes online without signing in, whoever it is for. */
export function AddDeviceForm({
  options,
  onAdded,
}: {
  options: AssignmentOption[];
  onAdded: () => void;
}) {
  const { t } = useTranslation('devices');
  const form = useForm<NewDevice>({
    defaultValues: { mac_address: '', label: '', assignment: null },
  });
  useUnsavedText(form.formState.isDirty);
  const fieldErrors = useServerFieldErrors(form.setError, ['mac_address']);
  const add = useActionMutation({
    mutationFn: devicesApi.create,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      spacing={2}
      noValidate
      aria-label={t('add.title')}
      sx={{ alignItems: 'flex-start', pt: 1 }}
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          add.mutate({ ...values, assignment: values.assignment ?? '' });
        })(e)
      }
    >
      <Hint>{t('add.hint')}</Hint>
      <RhfTextField
        control={form.control}
        name="mac_address"
        size="small"
        label={t('add.mac')}
        placeholder={t('add.mac_placeholder')}
        rules={{ required: t('required') }}
      />
      <RhfTextField
        control={form.control}
        name="label"
        size="small"
        label={t('add.label')}
        placeholder={t('add.label_placeholder')}
      />
      <Controller
        control={form.control}
        name="assignment"
        render={({ field }) => (
          <AssignmentPicker options={options} value={field.value} onChange={field.onChange} />
        )}
      />
      <Button type="submit" variant="contained" disabled={add.isPending}>
        {t('add.submit')}
      </Button>
    </Stack>
  );
}
