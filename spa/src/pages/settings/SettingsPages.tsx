import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { type SettingsView, useSettingsQuery } from '@/api/endpoints/settings';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';

import { BackupRestoreCards, ImportDevicesCard, StaleDevicesCard } from './DataCards';
import { CatalogCard, FilteringOptionsCard, FilterListsCard } from './FilteringCards';
import { TimeZoneCard, TroubleshootingAddressCard } from './HouseholdCards';
import { InterfaceCard } from './InterfaceCard';
import { NetworkCard, SweepCard } from './NetworkCard';
import { AdminLoginCard, CaCertCard } from './SecurityCards';

type Section = keyof SettingsView;

/** One Settings sub-page: a one-line intro, then its cards. Each card is
 *  keyed on its section's data, so after a save it shows what the server
 *  stored (e.g. 192.168.1.200 -> 192.168.1.200/32), as the classic page did
 *  by reloading. */
function SettingsFrame({
  intro,
  section,
  children,
}: {
  intro: string;
  section: Section;
  children: (data: SettingsView) => ReactNode;
}) {
  const query = useSettingsQuery();
  return (
    <>
      <Hint sx={{ mb: 2 }}>{intro}</Hint>
      <QueryState query={query}>
        {(data) => <div key={JSON.stringify(data[section])}>{children(data)}</div>}
      </QueryState>
    </>
  );
}

export function SettingsGeneralPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.general')} section="household">
      {(data) => (
        <>
          <InterfaceCard />
          <TimeZoneCard key={JSON.stringify(data.household)} data={data} />
        </>
      )}
    </SettingsFrame>
  );
}

export function SettingsSecurityPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.security')} section="security">
      {(data) => (
        <>
          <AdminLoginCard data={data} />
          <CaCertCard data={data} />
        </>
      )}
    </SettingsFrame>
  );
}

export function SettingsFilteringPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.filtering')} section="filtering">
      {(data) => (
        <>
          <FilteringOptionsCard data={data} />
          <FilterListsCard data={data} />
          <CatalogCard key={JSON.stringify(data.catalog)} data={data} />
        </>
      )}
    </SettingsFrame>
  );
}

export function SettingsNetworkPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.network')} section="network">
      {(data) => (
        <>
          <NetworkCard data={data} />
          <SweepCard data={data} />
        </>
      )}
    </SettingsFrame>
  );
}

export function SettingsTroubleshootingPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.troubleshooting')} section="household">
      {(data) => <TroubleshootingAddressCard data={data} />}
    </SettingsFrame>
  );
}

export function SettingsDevicesPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.devices')} section="devices">
      {(data) => (
        <>
          <ImportDevicesCard />
          <StaleDevicesCard data={data} />
        </>
      )}
    </SettingsFrame>
  );
}

export function SettingsBackupPage() {
  const { t } = useTranslation('settings');
  return (
    <SettingsFrame intro={t('pages.backup')} section="security">
      {() => <BackupRestoreCards />}
    </SettingsFrame>
  );
}
