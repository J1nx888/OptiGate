import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { useStateWhile } from '@/hooks/useStateWhile';

import { useDeviceUpdate } from './useDeviceUpdate';

/** What the parent calls the device. */
export function NameRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation(['devices', 'common']);
  const { busy, save } = useDeviceUpdate(data);
  const stored = data.device.label ?? '';
  const [name, setName] = useStateWhile(stored, stored);
  return (
    <ChangeRow title={t('add.label')} state={data.device.label ?? t('about.no_name')}>
      <Stack
        component="form"
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', gap: 1, pt: 1 }}
        noValidate
        aria-label={t('add.label')}
        onSubmit={(e) => {
          e.preventDefault();
          save({ label: name });
        }}
      >
        <TextField
          size="small"
          label={t('add.label')}
          placeholder={t('add.label_placeholder')}
          value={name}
          onChange={(e) => {
            setName(e.target.value);
          }}
        />
        <Button type="submit" variant="contained" disabled={busy}>
          {t('common:actions.save')}
        </Button>
      </Stack>
    </ChangeRow>
  );
}
