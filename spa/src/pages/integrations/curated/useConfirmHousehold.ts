import { useTranslation } from 'react-i18next';

import { useConfirm } from '@/hooks/useConfirm';

import type { CuratedText } from './text';
import { useConfirmTurnOn } from './useConfirmTurnOn';

/** Asks before the integration is turned on or off for the household.
 *  `people` are the children it is, or will again be, on for. */
export function useConfirmHousehold(text: CuratedText) {
  const { t } = useTranslation('common');
  const confirm = useConfirm();
  const confirmTurnOn = useConfirmTurnOn(text);
  const confirmTurnOff = (people: number) =>
    confirm({
      title: text('turn_off.title'),
      body: text('turn_off.body', { people }),
      points: [
        text('turn_off.unblocked'),
        text('turn_off.not_signed_out'),
        text('turn_off.watch_page'),
        text('turn_off.kept'),
      ],
      confirmLabel: t('confirm.agree'),
      destructive: true,
    });
  return (on: boolean, people: number) => (on ? confirmTurnOn(people) : confirmTurnOff(people));
}
