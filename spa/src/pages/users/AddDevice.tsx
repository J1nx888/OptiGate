import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { type DeviceDetail, devicesApi, useDeviceQuery } from '@/api/endpoints/devices';
import { useEntityLookups } from '@/api/endpoints/lookups';
import type { UserDetail } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { EntityPicker } from '@/components/EntityPicker';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { DEVICE_INVALIDATE } from '@/pages/devices/shared';

/** Gives a device OptiGate already knows to this child. */
export function AddDevice({
  user,
  theirs,
  onAdded,
}: {
  user: UserDetail['user'];
  theirs: number[];
  onAdded: () => void;
}) {
  const { t } = useTranslation('users');
  const lookups = useEntityLookups();
  const [picked, setPicked] = useState<number | null>(null);
  const others = (lookups.data?.devices ?? []).filter((device) => !theirs.includes(device.id));
  return (
    <Stack spacing={1.5} sx={{ maxWidth: 480 }}>
      <EntityPicker
        label={t('devices.pick')}
        options={others}
        loading={lookups.isPending}
        value={picked}
        onChange={setPicked}
      />
      {picked !== null && <PickedDevice key={picked} id={picked} user={user} onAdded={onAdded} />}
      <Hint>
        <Trans t={t} i18nKey="devices.new_hint" components={{ a: <AppLink to="/devices" /> }} />
      </Hint>
    </Stack>
  );
}

function PickedDevice({
  id,
  user,
  onAdded,
}: {
  id: number;
  user: UserDetail['user'];
  onAdded: () => void;
}) {
  const query = useDeviceQuery(id);
  return (
    <QueryState query={query}>
      {(data) => <GiveDevice device={data.device} user={user} onAdded={onAdded} />}
    </QueryState>
  );
}

/** Says what the device is now, since it stops being that. */
function GiveDevice({
  device,
  user,
  onAdded,
}: {
  device: DeviceDetail['device'];
  user: UserDetail['user'];
  onAdded: () => void;
}) {
  const { t } = useTranslation('users');
  const { kind, label } = device.assignment;
  const name = user.display_name;
  const give = useActionMutation({
    mutationFn: devicesApi.update,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: onAdded,
  });
  return (
    <>
      <Hint role="status">{t(`devices.now.${kind}`, { owner: label ?? '', name })}</Hint>
      <div>
        <Button
          variant="contained"
          size="small"
          disabled={give.isPending}
          onClick={() => {
            give.mutate({ id: device.id, assignment: `user:${String(user.id)}` });
          }}
        >
          {t('devices.give', { name })}
        </Button>
      </div>
    </>
  );
}
