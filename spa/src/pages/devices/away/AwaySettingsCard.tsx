import { useTranslation } from 'react-i18next';

import type {
  AppPhone,
  AwayView,
  DynamicDnsView,
  ManagedAppRelease,
} from '@/api/endpoints/awayFromHome';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { AddressForm } from './AddressForm';
import { AlertsForm } from './AlertsForm';
import { AppUpload } from './AppUpload';
import { SetupForm } from './SetupForm';
import { timeSince } from './timeSince';

/** The household's settings for protection away from home. All of them are
 *  changed at home only. */
export function AwaySettingsCard({ view, asOf }: { view: AwayView; asOf: number }) {
  const { t } = useTranslation('away');
  const { setup, ddns, alerts, app } = view;
  const phones = view.app_phones ?? [];
  const onOff = (on: boolean) => t(on ? 'settings.on' : 'settings.off');
  return (
    <SectionCard title={t('settings.title')}>
      <ListRows label={t('settings.title')}>
        <ChangeRow title={t('settings.protection')} state={onOff(setup.enabled)}>
          <AtHomeOnly>
            {/* A form starts again from what was saved. */}
            <SetupForm key={JSON.stringify(setup)} setup={setup} />
          </AtHomeOnly>
        </ChangeRow>
        <ChangeRow title={t('settings.address')} state={<AddressState ddns={ddns} asOf={asOf} />}>
          <AtHomeOnly>
            <AddressForm ddns={ddns} />
          </AtHomeOnly>
        </ChangeRow>
        <ChangeRow title={t('settings.alerts')} state={onOff(alerts.topic_set)}>
          <AtHomeOnly>
            <AlertsForm key={alerts.server} alerts={alerts} />
          </AtHomeOnly>
        </ChangeRow>
        <ChangeRow title={t('settings.app')} state={<AppState app={app} phones={phones} />}>
          <AtHomeOnly>
            <AppUpload app={app} phones={phones} />
          </AtHomeOnly>
        </ChangeRow>
      </ListRows>
    </SectionCard>
  );
}

/** Whether the phones' way home follows the home connection's address. */
function AddressState({ ddns, asOf }: { ddns: DynamicDnsView; asOf: number }) {
  const { t } = useTranslation('away');
  const { upkeep, checked_at: checked } = ddns;
  if (upkeep === 'kept' && checked) {
    return t('settings.address_checked', { since: timeSince(checked, asOf) });
  }
  return t(`settings.address_${upkeep ?? 'none'}`);
}

function AppState({ app, phones }: { app: ManagedAppRelease | null; phones: AppPhone[] }) {
  const { t, i18n } = useTranslation('away');
  if (!app) return t('settings.app_none');
  const version = app.version_name;
  if (phones.length === 0) return t('settings.app_version', { version });
  const names = (some: AppPhone[]) =>
    new Intl.ListFormat(i18n.language).format(some.map(({ label }) => label));
  const refused = phones.filter((phone) => phone.refused?.version === version);
  if (refused.length > 0) return t('settings.app_refused', { version, names: names(refused) });
  const behind = phones.filter((phone) => phone.app_version !== version);
  if (behind.length > 0) return t('settings.app_behind', { version, names: names(behind) });
  return t('settings.app_everywhere', { version });
}
