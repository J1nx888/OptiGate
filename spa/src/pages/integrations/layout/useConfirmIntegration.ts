import { useTranslation } from 'react-i18next';

import { useConfirm } from '@/hooks/useConfirm';

import type { SwitchText } from './text';

/** Asks before an integration that checks a site's own pages is turned on
 *  or off for the household. `people` are the children it is, or will again
 *  be, on for. */
export function useConfirmIntegration(text: SwitchText) {
  const { t } = useTranslation('common');
  const confirm = useConfirm();
  return (on: boolean, people: number) =>
    confirm(
      on
        ? {
            title: text('turn_on.title'),
            body: text('turn_on.body'),
            points: [
              people === 0
                ? text('turn_on.people_none')
                : text('turn_on.people', { count: people }),
              text('turn_on.others'),
            ],
            confirmLabel: t('confirm.agree'),
            destructive: false,
          }
        : {
            title: text('turn_off.title'),
            body: text('turn_off.body', { count: people }),
            points: [text('turn_off.unchecked'), text('turn_off.kept')],
            confirmLabel: t('confirm.agree'),
            destructive: true,
          },
    );
}
