import { useTranslation } from 'react-i18next';

import type { CuratedDevice } from '@/api/endpoints/curated';
import { useConfirm } from '@/hooks/useConfirm';

import type { CuratedText } from './text';

export interface SwitchablePerson {
  id: number;
  display_name: string;
  /** The integration is switched on for this person. */
  enabled: boolean;
  devices: CuratedDevice[];
}

/** Asks before a person's switch changes (internal #172), with what it means for
 *  them and their devices. */
export function useConfirmSwitch(text: CuratedText) {
  const { t } = useTranslation('common');
  const confirm = useConfirm();

  const devicesLine = ({ display_name: name, devices }: SwitchablePerson) => {
    const ready = devices.filter((device) => device.bump_eligible).length;
    if (ready > 0) return text('people.switch.on_ready', { count: ready });
    return devices.length === 0
      ? text('people.confirm_no_devices', { name })
      : text('people.confirm_none_ready', { name, count: devices.length });
  };

  return (person: SwitchablePerson, enabled: boolean) => {
    const name = person.display_name;
    return confirm({
      title: text(enabled ? 'people.switch.on_title' : 'people.switch.off_title', { name }),
      body: text('people.switch.body', { name }),
      points: enabled
        ? [
            text('people.switch.on_blocked', { name }),
            devicesLine(person),
            text('people.switch.on_not_signed_out'),
          ]
        : [
            text('people.switch.off_unrestricted', { name }),
            text('people.switch.off_not_signed_out'),
            text('people.switch.off_watch_page'),
          ],
      confirmLabel: t('confirm.agree'),
      destructive: !enabled,
    });
  };
}
