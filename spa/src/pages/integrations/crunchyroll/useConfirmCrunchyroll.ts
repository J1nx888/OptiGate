import { useTranslation } from 'react-i18next';

import type { CrunchyrollView } from '@/api/endpoints/integrations';
import { useConfirm } from '@/hooks/useConfirm';

/** Asks before Crunchyroll is turned on or off for the household, saying
 *  what will happen with this household's own numbers (internal #172). */
export function useConfirmCrunchyroll() {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();

  const whenOn = (view: CrunchyrollView) => {
    const managed = view.users.filter((user) => user.enabled);
    const nothingApproved = managed.filter((user) => user.shows === 0);
    const blocked = view.devices_blocked;
    return [
      t('crunchyroll.switch.on.decrypted', { count: view.devices_decrypted }),
      managed.length === 0
        ? t('crunchyroll.switch.on.nobody')
        : t('crunchyroll.switch.on.people', { count: managed.length }),
      ...(nothingApproved.length > 0
        ? [
            t('crunchyroll.switch.on.nothing_approved', {
              count: nothingApproved.length,
              names: nothingApproved.map((user) => user.display_name).join(', '),
            }),
          ]
        : []),
      blocked.length > 0
        ? t('crunchyroll.switch.on.blocked', { count: blocked.length, names: blocked.join(', ') })
        : t('crunchyroll.switch.on.blocked_none'),
      t('crunchyroll.switch.on.not_signed_out'),
      t('crunchyroll.switch.on.support_sites'),
      ...(view.has_stash ? [t('crunchyroll.switch.on.settings_back')] : []),
    ];
  };
  const whenOff = ({ devices_blocked: blocked, series }: CrunchyrollView) => [
    t('crunchyroll.switch.off.checks_stop'),
    t('crunchyroll.switch.off.not_signed_out'),
    blocked.length > 0
      ? t('crunchyroll.switch.off.unblocked', { count: blocked.length })
      : t('crunchyroll.switch.off.unblocked_none'),
    t('crunchyroll.switch.off.ordinary_rules'),
    t('crunchyroll.switch.off.kept', { count: series.length }),
  ];

  return (view: CrunchyrollView, on: boolean) =>
    confirm({
      title: t(on ? 'crunchyroll.switch.on.title' : 'crunchyroll.switch.off.title'),
      body: on
        ? t('crunchyroll.switch.on.body')
        : t('crunchyroll.switch.off.body', {
            people: view.users.filter((user) => user.enabled).length,
            devices: view.devices_decrypted,
          }),
      points: on ? whenOn(view) : whenOff(view),
      confirmLabel: t('common:confirm.agree'),
      destructive: !on,
    });
}
