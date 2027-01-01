import { useTranslation } from 'react-i18next';

import type { DeviceDetail } from '@/api/endpoints/devices';

import { SwitchRow } from '@/components/rows/SwitchRow';
import { useDeviceUpdate } from './useDeviceUpdate';

/** Whether someone has to sign in before the device gets online. */
export function SigningInRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const { busy, save } = useDeviceUpdate(data);
  const { assignment: owner, bypass_login, group_bypass_login, pending } = data.device;
  const state = () => {
    if (bypass_login) return t('signing.none');
    if (group_bypass_login) return t('signing.none_by_group', { name: owner.label ?? '' });
    if (pending) return t('signing.waiting');
    return owner.kind === 'user' ? t('signing.as', { name: owner.label ?? '' }) : t('signing.done');
  };
  return (
    <SwitchRow
      title={t('signing.title')}
      state={state()}
      label={t('signing.label')}
      on={bypass_login}
      busy={busy}
      onSwitch={(next) => {
        save({ bypass_login: next });
      }}
    >
      {t('signing.hint')}
    </SwitchRow>
  );
}
