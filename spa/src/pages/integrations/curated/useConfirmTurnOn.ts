import { useTranslation } from 'react-i18next';

import { useConfirm } from '@/hooks/useConfirm';

import type { CuratedText } from './text';

/** Asks before an integration is turned on for the household. `people` were
 *  switched on the last time it was on, and are on again. */
export function useConfirmTurnOn(text: CuratedText) {
  const { t } = useTranslation('common');
  const confirm = useConfirm();
  return (people: number) =>
    confirm({
      title: text('setup.confirm.title'),
      body: text('setup.confirm.body'),
      points: [
        people === 0
          ? text('setup.confirm.people_none')
          : text('setup.confirm.people', { count: people }),
        text('setup.confirm.not_signed_out'),
        text('setup.confirm.others'),
      ],
      confirmLabel: t('confirm.agree'),
      destructive: false,
    });
}
