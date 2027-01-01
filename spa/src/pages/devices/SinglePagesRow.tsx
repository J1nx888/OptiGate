import Link from '@mui/material/Link';
import { Trans, useTranslation } from 'react-i18next';

import type { DeviceDetail } from '@/api/endpoints/devices';

import { SwitchRow } from '@/components/rows/SwitchRow';
import { useAskCertificate } from './useAskCertificate';
import { useDeviceUpdate } from './useDeviceUpdate';

/** Whether rules for single pages and shows work on the device. */
export function SinglePagesRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const askCertificate = useAskCertificate();
  const { busy, save } = useDeviceUpdate(data);
  const { bump_enabled: on } = data.device;
  const onSwitch = async (next: boolean) => {
    if (next && !(await askCertificate())) return;
    save({ bump_enabled: next });
  };
  return (
    <SwitchRow
      title={t('pages.title')}
      state={t(on ? 'pages.on' : 'pages.off')}
      label={t('pages.label')}
      on={on}
      busy={busy}
      onSwitch={(next) => void onSwitch(next)}
    >
      <Trans t={t} i18nKey="pages.hint" components={{ a: <Link href="/ca-cert" /> }} />
    </SwitchRow>
  );
}
