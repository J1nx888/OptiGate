import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type ManagedApps,
  type ManagedLimits,
} from '@/api/endpoints/awayFromHome';
import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { phonePath } from '@/pages/devices/sections';
import { useConfirmTurnDown } from '@/pages/devices/useConfirmTurnDown';
import { UsageOff } from '@/pages/home/UsageOff';
import { ListRows } from '@/components/rows/ListRow';

import { type AppChoice, PhoneAppRow } from './PhoneAppRow';
import { type PhoneApp, phoneApps, RULE } from './phoneApps';

/** How many show before "Show all": a phone has dozens. */
const SHORT_LIST = 12;

/** The apps on a child's phone, each with its use today and one choice:
 *  allowed, some minutes a day, or not allowed. */
export function PhoneAppsCard({
  phone,
  name,
  phones,
  apps,
  limits,
}: {
  phone: { id: number; name: string };
  name: string;
  /** How many phones the child has. */
  phones: number;
  apps: ManagedApps;
  limits: ManagedLimits;
}) {
  const { t } = useTranslation('users');
  const [all, setAll] = useState(false);
  const { choose, busy } = useAppChoice(phone.id, name, apps.on);
  const listed = phoneApps(apps, limits);
  const shown = all ? listed : listed.slice(0, SHORT_LIST);
  const waiting = listed.filter((app) => app.rule === RULE.waiting).length;
  return (
    <SectionCard title={t('apps.title', { name, count: phones })}>
      {limits.usage_access === false && <UsageOff phone={phone} />}
      <Hint>{t('apps.hint')}</Hint>
      {!apps.on && <Hint>{t('apps.approvals_off')}</Hint>}
      {waiting > 1 && (
        <Hint>
          <AppLink to={phonePath(phone.id, 'apps')}>
            {t('apps.many', { phone: phone.name })}
          </AppLink>
        </Hint>
      )}
      {listed.length > 0 ? (
        <ListRows label={t('apps.list_aria', { name })}>
          {shown.map((app) => (
            <PhoneAppRow
              key={app.package}
              app={app}
              approvals={apps.on}
              counted={limits.usage_access === true}
              busy={busy}
              onChoose={(choice) => choose(app, choice)}
            />
          ))}
        </ListRows>
      ) : (
        <Hint>{t('apps.none')}</Hint>
      )}
      {shown.length < listed.length && (
        <Box>
          <Button
            size="small"
            onClick={() => {
              setAll(true);
            }}
          >
            {t('apps.show_all', { count: listed.length })}
          </Button>
        </Box>
      )}
    </SectionCard>
  );
}

/** An app to allow, for `minutes` a day or without a limit. */
interface Allowing {
  app: PhoneApp;
  minutes: number | null;
}

const changesLimit = ({ app, minutes }: Allowing) => minutes !== (app.limit?.minutes ?? null);

/** Saves a choice for one app: its limit, whether it is approved, or both. */
function useAppChoice(deviceId: number, name: string, approvals: boolean) {
  const confirmTurnDown = useConfirmTurnDown();
  const needsApproval = (app: PhoneApp) => approvals && !app.approved;
  const decide = useActionMutation({ mutationFn: awayApi.decideApps, invalidate: AWAY_INVALIDATE });
  const allow = useActionMutation({
    mutationFn: async ({ app, minutes }: Allowing) => {
      const setLimit = () =>
        awayApi.changeLimits({ deviceId, apps: [{ package: app.package, minutes }] });
      const approveIt = () =>
        awayApi.decideApps({
          deviceId,
          decisions: [{ package: app.package, decision: 'approved' }],
        });
      if (!changesLimit({ app, minutes })) return approveIt();
      const saved = await setLimit();
      // The limit first: if approving then fails, the app isn't open without it.
      return needsApproval(app) ? approveIt() : saved;
    },
    invalidate: AWAY_INVALIDATE,
  });

  const choose = async (app: PhoneApp, choice: AppChoice) => {
    if (choice.rule !== RULE.notAllowed) {
      const allowing = { app, minutes: choice.rule === RULE.minutes ? choice.minutes : null };
      if (changesLimit(allowing) || needsApproval(app)) allow.mutate(allowing);
    } else if (await confirmTurnDown([app], name)) {
      decide.mutate({
        deviceId,
        decisions: [{ package: app.package, decision: 'not_approved' }],
      });
    }
  };
  return { choose, busy: decide.isPending || allow.isPending };
}
