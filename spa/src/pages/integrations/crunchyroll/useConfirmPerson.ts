import { useTranslation } from 'react-i18next';

import type { CrunchyrollPerson } from '@/api/endpoints/integrations';
import { useConfirm } from '@/hooks/useConfirm';

/** Asks before Crunchyroll is switched on or off for a child, saying what
 *  that means for them. */
export function useConfirmPerson() {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();

  const whenOn = ({ display_name: name, shows, devices }: CrunchyrollPerson) => {
    const blocked = devices.filter((device) => !device.bump_eligible);
    return [
      shows > 0
        ? t('crunchyroll.person.on.approved', { name, count: shows })
        : t('crunchyroll.person.on.nothing_approved', { name }),
      t('crunchyroll.person.on.not_signed_out'),
      ...(blocked.length > 0
        ? [
            t('crunchyroll.person.on.blocked', {
              count: blocked.length,
              names: blocked.map((device) => device.label).join(', '),
            }),
          ]
        : []),
    ];
  };
  const whenOff = ({ display_name: name, shows, devices }: CrunchyrollPerson) => [
    t('crunchyroll.person.off.unrestricted', { name }),
    t('crunchyroll.person.off.not_signed_out'),
    t('crunchyroll.person.off.still_decrypted', {
      count: devices.filter((device) => device.bump_eligible).length,
    }),
    t('crunchyroll.person.off.kept', { count: shows }),
  ];

  return (person: CrunchyrollPerson, on: boolean) => {
    const name = person.display_name;
    return confirm({
      title: t(on ? 'crunchyroll.person.on.title' : 'crunchyroll.person.off.title', { name }),
      body: t(on ? 'crunchyroll.person.on.body' : 'crunchyroll.person.off.body', { name }),
      points: on ? whenOn(person) : whenOff(person),
      confirmLabel: t('common:confirm.agree'),
      destructive: !on,
    });
  };
}
