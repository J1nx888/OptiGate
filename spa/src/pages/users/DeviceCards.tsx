import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { Trans, useTranslation } from 'react-i18next';

import { userKeys, usersApi, type UserDetail } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

const DEVICES_LINK = { a: <AppLink to="/devices" />, strong: <strong /> };

/** "Pause the internet" for every (non-ignored) device of this person. */
export function UserPauseCard({
  userId,
  user,
  pause,
}: {
  userId: number;
  user: UserDetail['user'];
  pause: UserDetail['pause'];
}) {
  const { t } = useTranslation('users');
  const zone = useHouseholdZone();
  const confirm = useConfirm();
  const invalidate = [userKeys.all];
  const pauseUser = useActionMutation({ mutationFn: usersApi.pause, invalidate });
  const resumeUser = useActionMutation({ mutationFn: usersApi.resume, invalidate });
  const name = user.display_name;
  const busy = pauseUser.isPending || resumeUser.isPending;

  return (
    <SectionCard title={t('pause.title')}>
      {pause.pausable_device_count > 0 ? (
        <>
          <Hint>
            <Trans
              t={t}
              i18nKey="pause.hint"
              count={pause.pausable_device_count}
              values={{ name, paused: pause.paused_device_count }}
              components={DEVICES_LINK}
            />
          </Hint>
          {user.paused_at && (
            <Hint>
              <Trans
                t={t}
                i18nKey="pause.paused_since"
                values={{ name, at: formatTimestamp(user.paused_at, zone) }}
                components={DEVICES_LINK}
              />
            </Hint>
          )}
          <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
            <Button
              variant="contained"
              color="error"
              disabled={busy}
              onClick={async () => {
                if (await confirm({ body: t('pause.confirm', { name }) })) pauseUser.mutate(userId);
              }}
            >
              {t('pause.button', { name })}
            </Button>
            <Button
              variant="outlined"
              disabled={busy}
              onClick={() => {
                resumeUser.mutate(userId);
              }}
            >
              {t('pause.resume')}
            </Button>
          </Stack>
        </>
      ) : (
        <Hint>
          <Trans t={t} i18nKey="pause.no_devices" values={{ name }} components={DEVICES_LINK} />
        </Hint>
      )}
    </SectionCard>
  );
}

type DeviceRow = UserDetail['devices'][number];

/** Every device assigned to this person, ignored ones included. */
export function UserDevicesCard({
  userId,
  name,
  devices,
}: {
  userId: number;
  name: string;
  devices: DeviceRow[];
}) {
  const { t } = useTranslation('users');
  const status = (d: DeviceRow) =>
    d.ignored ? (
      <StatusChip tone="pending" label={t('devices.status.ignored')} />
    ) : d.paused ? (
      <StatusChip tone="blocked" label={t('devices.status.paused')} />
    ) : (
      <StatusChip tone="allowed" label={t('devices.status.active')} />
    );
  const columns: Column<DeviceRow>[] = [
    {
      id: 'mac',
      header: t('devices.columns.mac'),
      cell: (d) => (
        <AppLink to={`/devices/${d.id}?from=user:${userId}`}>
          <code>{d.mac_address}</code>
        </AppLink>
      ),
      sortKind: 'text',
      sortValue: (d) => d.mac_address,
    },
    {
      id: 'label',
      header: t('devices.columns.label'),
      cell: (d) => d.label ?? '',
      sortKind: 'text',
      sortValue: (d) => d.label,
    },
    {
      id: 'status',
      header: t('devices.columns.status'),
      cell: status,
      sortKind: 'text',
      sortValue: (d) => (d.ignored ? 'ignored' : d.paused ? 'paused' : 'active'),
    },
  ];
  return (
    <SectionCard title={t('devices.title', { count: devices.length })}>
      <DataTable
        tableId="userDevicesTable"
        ariaLabel={t('devices.aria')}
        columns={columns}
        rows={devices}
        getRowId={(d) => d.id}
        emptyText={t('devices.empty')}
      />
      <Hint>
        <Trans t={t} i18nKey="devices.hint" values={{ name }} components={DEVICES_LINK} />
      </Hint>
    </SectionCard>
  );
}
