import { useTranslation } from 'react-i18next';

import { useConfirm } from '@/hooks/useConfirm';

/** Asks whether OptiGate's certificate is on the device, before its single
 *  pages are checked: without it, those sites show warnings. */
export function useAskCertificate() {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  return () =>
    confirm({
      title: t('pages.ask_title'),
      body: t('pages.ask'),
      confirmLabel: t('pages.ask_yes'),
      destructive: false,
    });
}
