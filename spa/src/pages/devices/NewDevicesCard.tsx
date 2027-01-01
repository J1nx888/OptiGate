import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { DateTime } from 'luxon';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type AssignmentOption, devicesApi, type PendingDevice } from '@/api/endpoints/devices';
import { AppLink } from '@/components/AppLink';
import { SectionCard } from '@/components/SectionCard';
import { formatRecent } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { AssignmentPicker } from './AssignmentPicker';
import { DEVICE_INVALIDATE } from './shared';
import { useDeviceName } from './useDeviceName';

/** Devices with no internet until a parent says whose they are. */
export function NewDevicesCard({
  devices,
  options,
  asOf,
}: {
  devices: PendingDevice[];
  options: AssignmentOption[];
  asOf: number;
}) {
  const { t } = useTranslation('devices');
  return (
    <SectionCard title={t('new.title')} highlight>
      <ListRows label={t('new.title')}>
        {devices.map((device) => (
          <NewDevice key={device.id} device={device} options={options} asOf={asOf} />
        ))}
      </ListRows>
    </SectionCard>
  );
}

function NewDevice({
  device,
  options,
  asOf,
}: {
  device: PendingDevice;
  options: AssignmentOption[];
  asOf: number;
}) {
  const { t } = useTranslation('devices');
  const [whose, setWhose] = useState<string | null>(null);
  const answer = useAnswer(device);
  const name = useDeviceName()(device);
  return (
    <ListRow
      hint={<FirstSeen device={device} asOf={asOf} />}
      actions={
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
          <AssignmentPicker options={options} value={whose} onChange={setWhose} />
          <Button
            variant="contained"
            size="small"
            aria-label={t('new.save_aria', { name })}
            disabled={whose === null || answer.busy}
            sx={{ alignSelf: 'flex-start' }}
            onClick={() => {
              if (whose !== null) answer.save(whose);
            }}
          >
            {t('new.save')}
          </Button>
          <Button
            size="small"
            aria-label={t('new.not_now_aria', { name })}
            title={t('new.not_now_title')}
            disabled={answer.busy}
            sx={{ alignSelf: 'flex-start' }}
            onClick={answer.notNow}
          >
            {t('new.not_now')}
          </Button>
        </Stack>
      }
    >
      <AppLink to={`/devices/${String(device.id)}`}>{name}</AppLink>
    </ListRow>
  );
}

function FirstSeen({ device, asOf }: { device: PendingDevice; asOf: number }) {
  const { t } = useTranslation('devices');
  const zone = useHouseholdZone();
  const at = (iso: string) => formatRecent(iso, zone, DateTime.fromMillis(asOf));
  const { created_at: firstSeen, login_attempts: refused } = device;
  return [
    firstSeen && t('new.first_seen', { at: at(firstSeen) }),
    t('new.no_internet'),
    refused?.last_attempt &&
      t('new.refused', { count: refused.count, at: at(refused.last_attempt) }),
  ]
    .filter(Boolean)
    .join(' ');
}

/** What each answer does. */
function useAnswer(device: PendingDevice) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const invalidate = DEVICE_INVALIDATE;
  const assign = useActionMutation({ mutationFn: devicesApi.update, invalidate });
  const letOnline = useActionMutation({ mutationFn: devicesApi.bypassLogin, invalidate });
  const ignore = useActionMutation({ mutationFn: devicesApi.bulkIgnore, invalidate });
  const dismiss = useActionMutation({ mutationFn: devicesApi.dismissPending, invalidate });
  const { id } = device;

  const askIgnore = async () => {
    const ok = await confirm({
      body: t('new.confirm_not_filtered'),
      confirmLabel: t('whose.ignored'),
    });
    if (ok) ignore.mutate({ ids: [id], ignored: true });
  };

  return {
    busy: assign.isPending || letOnline.isPending || ignore.isPending || dismiss.isPending,
    save: (whose: string) => {
      if (whose === 'ignored') {
        void askIgnore();
      } else if (whose === '') {
        letOnline.mutate(id);
      } else {
        assign.mutate({ id, assignment: whose });
      }
    },
    notNow: () => {
      dismiss.mutate(id);
    },
  };
}
