import { type DeviceDetail, deviceKeys, devicesApi } from '@/api/endpoints/devices';
import { PinBlockingCard } from '@/components/PinBlockingCard';

/** A device's own switch for connections that skip OptiGate's DNS. */
export function DevicePinBlocking({ data }: { data: DeviceDetail }) {
  const d = data.device;
  return (
    <PinBlockingCard
      on={d.dns_pin_enforce}
      checking={data.dns_pinning_checking}
      coveredBy={d.user_dns_pin_enforce ? d.assignment.label : null}
      bump={d.bump_enabled}
      save={(enforce) => devicesApi.setDnsPinning({ id: d.id, enforce })}
      invalidate={[deviceKeys.detail(d.id)]}
    />
  );
}
