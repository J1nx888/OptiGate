import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useColorScheme } from '@mui/material/styles';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { BUNDLED, type DnsVersionsView, useDnsVersionsQuery } from '@/api/endpoints/dnsVersions';
import { type KidsAlertsView, useKidsAlertsQuery } from '@/api/endpoints/kidsAlerts';
import { useLocalNamesQuery } from '@/api/endpoints/localNames';
import type { SettingsView } from '@/api/endpoints/settings';
import { type UpdatesView, useUpdatesQuery } from '@/api/endpoints/updates';
import { useRemote } from '@/auth/useRemote';
import type { RowPart } from '@/components/rows/PartsRow';
import type { SettingKey } from '@/pages/system/sections';

import { certificateEnd, zoneName } from './dates';
import { ChildAlertsSetting } from './ChildAlertsSetting';
import {
  BackupDownload,
  BackupRestore,
  ImportDevicesSetting,
  OldDevices,
  OldDevicesDays,
} from './DataSettings';
import { DnsVersionSetting } from './DnsVersionSetting';
import { HelpPageSetting } from './HelpPageSetting';
import { HomeNamesSetting } from './HomeNamesSetting';
import { LookSetting } from './LookSetting';
import {
  DiscoverySetting,
  HomeAddressesSetting,
  InterruptionsSetting,
  OwnAddressSetting,
} from './NetworkSettings';
import { CertificateSetting, SignInSetting } from './SecuritySettings';
import { DEFAULT_LOOK, helpPageHost } from './shared';
import { TimeZoneSetting } from './TimeZoneSetting';
import { CheckForUpdates, UpdatesSetting } from './UpdatesSetting';
import { useDetectedTimeZone } from './useDetectedTimeZone';

export interface SettingRow {
  /** How it is now, in words; empty until it is known. */
  state: string;
  aside?: ReactNode;
  parts: RowPart[];
}

/** How each setting of the System page is now, and what changes it. */
export function useSettingRows(data: SettingsView): Record<SettingKey, SettingRow> {
  const { t } = useTranslation(['settings', 'nav', 'common']);
  const { mode } = useColorScheme();
  const remote = useRemote();
  const detectedZone = useDetectedTimeZone(data);
  const alerts = useKidsAlertsQuery().data;
  const updates = useUpdatesQuery().data;
  const dnsVersions = useDnsVersionsQuery().data;
  const names = useLocalNamesQuery().data?.items;
  const words = useStateWords();
  const { security, household, network, devices } = data;
  const staleDays = devices.device_stale_days;

  const part = (key: SettingKey, id: string, button: string, content: ReactNode): RowPart => ({
    id,
    button,
    name: t('common:actions.of', { action: button, name: t(`nav:setting_${key}`) }),
    content: <Stack spacing={1.5}>{content}</Stack>,
  });
  const change = (key: SettingKey, content: ReactNode) =>
    part(key, 'change', t('common:actions.change'), content);
  const onOff = (on: boolean) => (on ? t('rows.on') : t('rows.off'));
  /** What works only on the home addresses: `whileOn`, once there are any. */
  const onHomeAddresses = (on: boolean, whileOn: string) => {
    if (!on) return t('rows.off');
    return network.local_network ? whileOn : t('rows.needs_home_addresses');
  };

  return {
    look: {
      state: t(`interface.appearance_${mode ?? DEFAULT_LOOK}`),
      parts: [change('look', <LookSetting />)],
    },
    'sign-in': {
      state: t('rows.sign_in', { name: security.admin_username }),
      parts: [
        change(
          'sign-in',
          <SignInSetting key={security.admin_username} username={security.admin_username} />,
        ),
      ],
    },
    'time-zone': {
      state: detectedZone
        ? t('household.detected', { zone: detectedZone })
        : zoneName(household.household_time_zone),
      parts: [
        change('time-zone', <TimeZoneSetting key={household.household_time_zone} data={data} />),
      ],
    },
    'child-alerts': {
      state: words.alerts(alerts),
      parts: [change('child-alerts', <ChildAlertsSetting />)],
    },
    backup: {
      state: t('rows.backup'),
      parts: [
        part('backup', 'download', t('rows.download'), <BackupDownload />),
        part('backup', 'restore', t('rows.restore'), <BackupRestore />),
      ],
    },
    updates: {
      state: words.release(updates),
      aside: <CheckForUpdates data={updates} />,
      parts: [change('updates', <UpdatesSetting />)],
    },
    'dns-version': {
      state: words.dnsVersion(dnsVersions),
      parts: [change('dns-version', <DnsVersionSetting />)],
    },
    'home-addresses': {
      state: network.local_network || t('rows.no_home_addresses'),
      parts: [change('home-addresses', <HomeAddressesSetting data={data} />)],
    },
    discovery: {
      state: onHomeAddresses(
        network.network_sweep_enabled,
        t('rows.every_minutes', { count: network.network_sweep_interval_minutes }),
      ),
      parts: [change('discovery', <DiscoverySetting data={data} />)],
    },
    'home-names': {
      state: names
        ? names[0]
          ? t('rows.names', { count: names.length, name: names[0].name })
          : t('rows.no_names')
        : '',
      parts: [change('home-names', <HomeNamesSetting />)],
    },
    'help-page': {
      state: `http://${helpPageHost(household.optigate_hostname_prefix)}`,
      parts: [
        change(
          'help-page',
          <HelpPageSetting key={household.optigate_hostname_prefix} data={data} />,
        ),
      ],
    },
    certificate: {
      state: words.certificate(data),
      aside: (
        <Button
          size="small"
          variant="outlined"
          href="/ca-cert"
          disabled={remote}
          aria-label={t('security.ca_download')}
        >
          {t('rows.download')}
        </Button>
      ),
      parts: [change('certificate', <CertificateSetting data={data} />)],
    },
    'import-devices': {
      state: t('rows.import'),
      parts: [part('import-devices', 'file', t('rows.choose_file'), <ImportDevicesSetting />)],
    },
    'old-devices': {
      state:
        staleDays === null
          ? t('rows.off')
          : t('rows.old_devices', { count: devices.stale_devices.length, days: staleDays }),
      parts: [
        ...(staleDays === null
          ? []
          : [part('old-devices', 'list', t('rows.see_them'), <OldDevices data={data} />)]),
        change('old-devices', <OldDevicesDays key={staleDays} data={data} />),
      ],
    },
    'own-address': {
      state: onHomeAddresses(network.snat_enabled, t('rows.on')),
      parts: [change('own-address', <OwnAddressSetting data={data} />)],
    },
    interruptions: {
      state: onOff(network.arp_stall_detector_enabled),
      parts: [change('interruptions', <InterruptionsSetting data={data} />)],
    },
  };
}

/** The states that take more than a word. */
function useStateWords() {
  const { t } = useTranslation('settings');
  const releaseNow = (view: UpdatesView, version: string): string => {
    const { job } = view;
    if (job && job.phase !== 'done') {
      const what = job.action === 'go_back' ? 'updates.job_go_back' : 'updates.job_upgrade';
      return t('rows.unfinished', {
        version,
        job: t(what, { version: job.to_version ?? '' }),
        phase: t(`updates.phases.${job.phase}`),
      });
    }
    if (view.update_available && view.latest) {
      return t('rows.newer', { version, latest: view.latest.version });
    }
    const checked = view.enabled && view.checked_at && !view.check_error;
    return checked ? t('rows.newest', { version }) : version;
  };

  return {
    alerts: (view: KidsAlertsView | undefined): string => {
      if (!view) return '';
      if (!view.enabled) return t('rows.off');
      const on = view.people.filter((person) => person.on).map((person) => person.name);
      return on.length ? t('rows.alerts_on', { names: on.join(', ') }) : t('rows.alerts_nobody');
    },
    release: (view: UpdatesView | undefined): string => {
      if (!view) return '';
      if (!view.service_installed) return t('rows.no_upgrades');
      const version = view.installed?.version;
      if (!version) return t('rows.development');
      const state = releaseNow(view, version);
      return view.enabled && view.check_error ? t('rows.check_failed', { state }) : state;
    },
    dnsVersion: (view: DnsVersionsView | undefined): string => {
      if (!view) return '';
      const version = view.running?.number;
      if (!version) return t('dns_versions.running_unknown');
      const { job } = view;
      if (job && job.phase !== 'done') {
        return t('rows.unfinished', {
          version,
          job: t('rows.dns_switch', { version: job.version }),
          phase: t(`dns_versions.phases.${job.phase}`),
        });
      }
      return view.running?.version === BUNDLED
        ? t('rows.dns_bundled', { version })
        : t('rows.dns_built', { version });
    },
    certificate: ({ security }: SettingsView): string => {
      if (!security.ca_cert) return t('rows.no_certificate');
      const end = certificateEnd(security.ca_cert.expires);
      if (!end) return security.ca_cert.expires ?? '';
      return end.past
        ? t('rows.certificate_over', { month: end.month })
        : t('rows.certificate_good', { month: end.month });
    },
  };
}
