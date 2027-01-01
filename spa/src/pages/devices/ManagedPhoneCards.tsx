import Box from '@mui/material/Box';

import type { ManagedPhone, ProtectedDevice } from '@/api/endpoints/awayFromHome';
import type { DeviceDetail } from '@/api/endpoints/devices';
import { useRemote } from '@/auth/useRemote';

import { PhoneDebuggingCard } from './PhoneDebugging';
import {
  AppsGroup,
  ConnectionGroup,
  DeviceSettingsGroup,
  LocationMessagesGroup,
  SafetyGroup,
  ScreenTimeGroup,
} from './PhoneGroups';
import { PhoneHoldCard } from './PhoneHold';
import { PhoneNotices } from './PhoneNotices';
import { WaitingSafetyAlerts } from './PhoneSafetyAlerts';
import { PhoneStatusCard } from './PhoneStatusCard';
import { useSectionFromHash } from './useSectionFromHash';

/** The page of a phone the OptiGate app manages (internal #684): what a parent
 *  looks for first is always in view, two cards beside each other on a
 *  computer; the rest folds into groups. */
export function ManagedPhoneCards({
  data,
  peer,
  managed,
}: {
  data: DeviceDetail;
  peer: ProtectedDevice;
  managed: ManagedPhone;
}) {
  const remote = useRemote();
  useSectionFromHash();
  const d = data.device;
  const name = d.label ?? d.mac_address;
  const group = { data, name, managed };

  return (
    <>
      <PhoneNotices deviceId={d.id} managed={managed} />
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: 'repeat(2, minmax(0, 1fr))' },
          gap: 2,
          mb: 2,
          '& > .MuiCard-root': { mb: 0 },
        }}
      >
        <PhoneStatusCard peer={peer} on={data.away.enabled} managed={managed} />
        <PhoneHoldCard deviceId={d.id} name={name} hold={managed.hold} />
        {managed.debugging && (
          <PhoneDebuggingCard
            deviceId={d.id}
            name={name}
            until={managed.debugging.until}
            reported={managed.heartbeat?.debugging ?? null}
            remote={remote}
          />
        )}
        {managed.safety && <WaitingSafetyAlerts deviceId={d.id} />}
      </Box>
      <Box>
        <ScreenTimeGroup {...group} />
        <AppsGroup {...group} />
        <SafetyGroup {...group} />
        <LocationMessagesGroup {...group} />
        <ConnectionGroup {...group} peer={peer} />
        <DeviceSettingsGroup {...group} />
      </Box>
    </>
  );
}
