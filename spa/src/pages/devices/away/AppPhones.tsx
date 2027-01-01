import Alert from '@mui/material/Alert';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { AppPhone } from '@/api/endpoints/awayFromHome';
import { RefusedUpdate } from '@/components/RefusedUpdate';
import { Hint } from '@/components/SectionCard';

const BYTES_PER_MB = 1024 * 1024;

/** Rounded down, so a file just over the room never shows as fitting. */
const megabytes = (bytes: number) => Math.floor(bytes / BYTES_PER_MB);

/** Which version each managed phone has, and the update it couldn't take (internal #599). */
export function AppPhones({ phones }: { phones: AppPhone[] }) {
  const { t } = useTranslation('away');
  return (
    <Stack spacing={1}>
      {phones.map((phone) => (
        <Hint key={phone.device_id}>
          {t('app.phone', { name: phone.label, version: phone.app_version })}
        </Hint>
      ))}
      {phones.map(
        (phone) =>
          phone.refused && (
            <RefusedUpdate key={phone.device_id} name={phone.label} update={phone.refused} />
          ),
      )}
    </Stack>
  );
}

/** Before the upload: the phones that can't take a file this large. */
export function TooLargeFor({ phones, size }: { phones: AppPhone[]; size: number }) {
  const { t } = useTranslation('away');
  const without = phones.filter((phone) => phone.max_bytes !== null && phone.max_bytes < size);
  if (without.length === 0) return null;
  return (
    <Alert severity="warning">
      {without.map((phone) => (
        <div key={phone.device_id}>
          {t('app.too_large_for', {
            name: phone.label,
            size: Math.ceil(size / BYTES_PER_MB),
            room: megabytes(phone.max_bytes ?? 0),
          })}
        </div>
      ))}
    </Alert>
  );
}
