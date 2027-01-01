import FormControlLabel from '@mui/material/FormControlLabel';
import Switch from '@mui/material/Switch';
import { Trans, useTranslation } from 'react-i18next';

import {
  KIDS_ALERTS_INVALIDATE,
  kidsAlertsApi,
  useKidsAlertsQuery,
} from '@/api/endpoints/kidsAlerts';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { settingPath } from '@/pages/system/sections';

import { ChangeRow } from '@/components/rows/ChangeRow';

/** One person's switch for alerts on their devices (internal #265). Hidden
 *  until the view loads; while the household is off, it says where to
 *  switch it on. */
export function KidsAlertsRow({ userId, name }: { userId: number; name: string }) {
  const { t } = useTranslation(['users', 'common']);
  const confirm = useConfirm();
  const query = useKidsAlertsQuery();
  const save = useActionMutation({
    mutationFn: kidsAlertsApi.setPerson,
    invalidate: KIDS_ALERTS_INVALIDATE,
  });
  const person = query.data?.people.find((p) => p.id === userId);
  if (!query.data || !person) return null;

  const toggle = async (on: boolean) => {
    if (!on && person.devices_on > 0) {
      const ok = await confirm({
        title: t('kids_alerts.off_title', { name }),
        body: t('kids_alerts.off_body', { name, count: person.devices_on }),
        confirmLabel: t('common:confirm.agree'),
      });
      if (!ok) return;
    }
    save.mutate({ userId, on });
  };

  const state = () => {
    if (!query.data.enabled) return t('kids_alerts.state.household_off');
    if (!person.on) return t('kids_alerts.state.off');
    return t('kids_alerts.state.on', { count: person.devices_on });
  };

  return (
    <ChangeRow title={t('kids_alerts.title', { name })} state={state()}>
      {query.data.enabled ? (
        <>
          <FormControlLabel
            label={t('kids_alerts.switch', { name })}
            control={
              <Switch
                checked={person.on}
                disabled={save.isPending}
                onChange={(e) => void toggle(e.target.checked)}
              />
            }
          />
          {person.on && (
            <Hint>
              {person.devices_on > 0
                ? t('kids_alerts.devices_on', { count: person.devices_on })
                : t('kids_alerts.no_devices', { name })}
            </Hint>
          )}
        </>
      ) : (
        <Hint>
          <Trans
            t={t}
            i18nKey="kids_alerts.household_off"
            components={{ a: <AppLink to={settingPath('child-alerts')} /> }}
          />
        </Hint>
      )}
    </ChangeRow>
  );
}
