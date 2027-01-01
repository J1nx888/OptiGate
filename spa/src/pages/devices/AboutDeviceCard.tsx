import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { type DeviceAlert, useKidsAlertsQuery } from '@/api/endpoints/kidsAlerts';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { rulesPath } from '@/pages/rules/sections';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { DeleteRow } from '@/components/rows/DeleteRow';

import { AwayCard } from './AwayCard';
import { DeviceAlertsCard } from './DeviceAlertsCard';
import { DevicePinBlocking } from './DevicePinBlocking';
import { FilteringRow } from './FilteringRow';
import { NameRow } from './NameRow';
import { SigningInRow } from './SigningInRow';
import { SinglePagesRow } from './SinglePagesRow';
import { useDeleteDevice } from './useDeleteDevice';
import { useDeviceName } from './useDeviceName';
import { WhoseRow } from './WhoseRow';

/** A device's settings, one row each. Those that do nothing for a device
 *  that isn't filtered come back once it is. */
export function AboutDeviceCard({ data, onEnrol }: { data: DeviceDetail; onEnrol: () => void }) {
  const { t } = useTranslation('devices');
  const { device } = data;
  const filtered = !device.effective_ignored;
  return (
    <SectionCard title={t('about.title')}>
      <ListRows label={t('about.title')}>
        <NameRow data={data} />
        <WhoseRow data={data} />
        <FilteringRow data={data} />
        {filtered && <SinglePagesRow data={data} />}
        {filtered && <SigningInRow data={data} />}
        {/* A device that isn't filtered can't be protected (internal #214). One
            that already is keeps its row. */}
        {(filtered || data.away.peer) && <AwayRow data={data} onEnrol={onEnrol} />}
        <AlertsRow deviceId={device.id} alerts={data.alerts} />
        {filtered && <PinRow data={data} />}
        {filtered && <OwnSitesRow deviceId={device.id} />}
        <DeleteRow deletion={useDeleteDevice(device)} />
      </ListRows>
      {!filtered && <Hint>{t('about.more_when_filtered')}</Hint>}
    </SectionCard>
  );
}

function AwayRow({ data, onEnrol }: { data: DeviceDetail; onEnrol: () => void }) {
  const { t } = useTranslation(['devices', 'away']);
  const { device, away } = data;
  const state = () => {
    if (!away.peer) return t('about.off');
    return away.enabled ? t(`away:status.${away.peer.status}`) : t('away:card.feature_off');
  };
  return (
    <ChangeRow title={t('about.away')} state={state()}>
      <AwayCard deviceId={device.id} name={useDeviceName()(device)} away={away} onEnrol={onEnrol} />
    </ChangeRow>
  );
}

/** Not there while alerts are off for the household and the device has none. */
function AlertsRow({ deviceId, alerts }: { deviceId: number; alerts: DeviceAlert[] }) {
  const { t } = useTranslation('devices');
  const household = useKidsAlertsQuery().data?.enabled ?? false;
  if (!household && !alerts.length) return null;
  const apps = alerts.filter((alert) => alert.installed).length;
  const browsers = alerts.length - apps;
  const state = [
    browsers > 0 && t('about.alerts_browsers', { count: browsers }),
    apps > 0 && t('about.alerts_apps', { count: apps }),
  ].filter(Boolean);
  return (
    <ChangeRow title={t('about.alerts')} state={state.join(', ') || t('about.off')}>
      <DeviceAlertsCard deviceId={deviceId} alerts={alerts} />
    </ChangeRow>
  );
}

function PinRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation(['devices', 'users']);
  const { assignment: owner, dns_pin_enforce: own, user_dns_pin_enforce: owners } = data.device;
  const state = () => {
    if (!own && !owners) return t('users:account.pin_off');
    if (!data.dns_pinning_checking) return t('users:account.pin_not_checking');
    return owners
      ? t('about.pin_by_owner', { name: owner.label ?? '' })
      : t('users:account.pin_on');
  };
  return (
    <ChangeRow title={t('users:account.pin_title')} state={state()}>
      <DevicePinBlocking data={data} />
    </ChangeRow>
  );
}

function OwnSitesRow({ deviceId }: { deviceId: number }) {
  const { t } = useTranslation('devices');
  return (
    <ListRow
      hint={t('about.own_sites_hint')}
      actions={
        <Button
          size="small"
          variant="outlined"
          component={RouterLink}
          to={`${rulesPath('sites')}&target=device:${String(deviceId)}`}
          aria-label={t('about.own_sites_aria')}
        >
          {t('list.open')}
        </Button>
      }
    >
      {t('about.own_sites')}
    </ListRow>
  );
}
