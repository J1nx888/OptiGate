import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { ManagedPhone, ProtectedDevice } from '@/api/endpoints/awayFromHome';
import type { DeviceDetail } from '@/api/endpoints/devices';
import { useRemote } from '@/auth/useRemote';
import { StatusChip } from '@/components/badges';
import { PhoneMessagesSection } from '@/components/PhoneMessages';

import { BedtimeAppsSection } from './BedtimeApps';
import { BlocksCard } from './BlocksCard';
import { DeviceAlertsCard } from './DeviceAlertsCard';
import { DeviceInfoTable } from './DeviceInfoTable';
import { DevicePinBlocking } from './DevicePinBlocking';
import { DeviceSettingsCard } from './DeviceSettingsCard';
import { LimitsSection } from './Limits';
import { ManagedAppsSection } from './ManagedApps';
import { ManagedPhoneTable } from './ManagedPhone';
import { ParentCodeSection } from './ParentCode';
import { ForgetPhone } from './ForgetPhone';
import { PeerTable } from './PeerTable';
import { PhoneBypassSection } from './PhoneBypass';
import { PhoneGroup } from './PhoneGroup';
import { PhoneLocationSection } from './PhoneLocation';
import { PhoneSafetySection } from './PhoneSafety';
import { RemoveManagement } from './RemoveManagement';
import { safetyReport } from './safetyReport';
import { isWaitingApp } from './waitingApp';

interface GroupProps {
  data: DeviceDetail;
  name: string;
  managed: ManagedPhone;
}

/** Requests for time, limits, bedtime apps and schedules. */
export function ScreenTimeGroup({ data, name, managed }: GroupProps) {
  const { t } = useTranslation(['devices', 'away']);
  const d = data.device;
  const { limits, bedtime } = managed;
  const person = managed.apps?.person?.name;
  const asking = limits?.requests.length ?? 0;
  const summary = () => {
    if (!limits) return t('sections.schedules', { count: data.schedules.length });
    const { used, minutes } = limits.today;
    return minutes === null
      ? t('away:limits.today_none', { used })
      : t('away:limits.today_limit', { used, minutes });
  };

  return (
    <PhoneGroup
      section="screen-time"
      summary={summary()}
      badges={
        <>
          {d.pause && <StatusChip tone="blocked" label={t('sections.paused')} />}
          {asking > 0 && (
            <StatusChip tone="pending" label={t('sections.asking', { count: asking })} />
          )}
        </>
      }
    >
      {limits && person && <LimitsSection deviceId={d.id} person={person} limits={limits} />}
      {bedtime && person && (
        <BedtimeAppsSection deviceId={d.id} person={person} bedtime={bedtime} />
      )}
      <BlocksCard
        target="device"
        id={d.id}
        name={name}
        blocking={data}
        notFiltered={d.effective_ignored}
      />
    </PhoneGroup>
  );
}

/** Install approvals; nothing from a box before them. */
export function AppsGroup({ data, managed }: GroupProps) {
  const { t } = useTranslation('devices');
  const apps = managed.apps;
  if (!apps) return null;
  const waiting = apps.on ? apps.apps.filter(isWaitingApp).length : 0;
  const approved = apps.apps.filter((app) => app.decision === 'approved').length;
  const summary = () => {
    if (!apps.person) return t('sections.no_person');
    return apps.on ? t('sections.approved', { count: approved }) : t('sections.approvals_off');
  };

  return (
    <PhoneGroup
      section="apps"
      homeOnly
      summary={summary()}
      badges={
        waiting > 0 && (
          <StatusChip tone="pending" label={t('sections.waiting', { count: waiting })} />
        )
      }
    >
      <ManagedAppsSection deviceId={data.device.id} apps={apps} />
    </PhoneGroup>
  );
}

/** Safety scanning's switch, categories and handled alerts; the waiting
 *  ones are at the page's top. */
export function SafetyGroup({ data, name, managed }: GroupProps) {
  const { t } = useTranslation('devices');
  const remote = useRemote();
  const safety = managed.safety;
  if (!safety) return null;
  const report = safetyReport(managed.heartbeat);
  const trouble =
    safety.scanning && (report?.state === 'degraded' || report?.state === 'no_permission');
  const unchecked = report?.found?.waiting ?? 0;
  const summary = () => {
    if (!safety.scanning) return t('sections.off');
    return unchecked > 0 ? t('sections.unchecked', { count: unchecked }) : t('sections.on');
  };

  return (
    <PhoneGroup
      section="safety"
      homeOnly
      summary={summary()}
      badges={trouble && <StatusChip tone="blocked" label={t('sections.attention')} />}
    >
      <PhoneSafetySection
        deviceId={data.device.id}
        name={name}
        scanning={safety.scanning}
        categories={safety.categories}
        pushSearches={safety.push_searches}
        checker={safety.checker}
        report={report}
        remote={remote}
      />
    </PhoneGroup>
  );
}

/** Where the phone is, and messages to it. */
export function LocationMessagesGroup({ data, name, managed }: GroupProps) {
  const { t } = useTranslation(['devices', 'away']);
  const remote = useRemote();
  const { location } = managed;
  const messages = managed.removal_requested_at === null;
  if (!location && !messages) return null;

  return (
    <PhoneGroup
      section="location-messages"
      homeOnly={Boolean(location)}
      summary={
        location ? t(location.sharing ? 'sections.sharing_on' : 'sections.sharing_off') : undefined
      }
    >
      {location && (
        <PhoneLocationSection
          deviceId={data.device.id}
          name={name}
          location={location}
          state={managed.heartbeat?.location_state ?? null}
          remote={remote}
        />
      )}
      {messages && (
        <Stack spacing={1}>
          <Typography variant="subtitle1" component="h3">
            {t('away:messages.title')}
          </Typography>
          <PhoneMessagesSection
            target={{ kind: 'device', id: data.device.id }}
            hint={t('away:messages.device_hint', { name })}
          />
        </Stack>
      )}
    </PhoneGroup>
  );
}

/** The parent code, the full report, addresses and emergency bypasses. */
export function ConnectionGroup({
  data,
  name,
  managed,
  peer,
}: GroupProps & { peer: ProtectedDevice }) {
  const { t } = useTranslation('devices');
  const remote = useRemote();

  return (
    <PhoneGroup
      section="connection"
      homeOnly
      summary={t('sections.app_version', { version: managed.app_version })}
    >
      <ParentCodeSection
        deviceId={data.device.id}
        name={name}
        available={managed.parent_code}
        remote={remote}
      />
      <Stack spacing={2}>
        <ManagedPhoneTable managed={managed} />
        <PeerTable peer={peer} />
        <DeviceInfoTable device={data.device} />
      </Stack>
      {managed.bypass && <PhoneBypassSection bypass={managed.bypass} />}
    </PhoneGroup>
  );
}

/** The phone's name and person, how it is filtered, and ending the app's control. */
export function DeviceSettingsGroup({ data, name, managed }: GroupProps) {
  const { t } = useTranslation('devices');
  const d = data.device;
  const assigned = () => {
    if (d.effective_ignored) return t('exception.not_filtered');
    return d.assignment.label ?? t('whose.nobody');
  };

  return (
    <PhoneGroup section="device-settings" homeOnly summary={assigned()}>
      <DeviceSettingsCard data={data} />
      {/* Only an authenticated, filtered device's traffic is checked. */}
      {!d.effective_ignored && <DevicePinBlocking data={data} />}
      <DeviceAlertsCard deviceId={d.id} alerts={data.alerts} />
      <RemoveManagement deviceId={d.id} requested={managed.removal_requested_at !== null} />
      <ForgetPhone deviceId={d.id} name={name} />
    </PhoneGroup>
  );
}
