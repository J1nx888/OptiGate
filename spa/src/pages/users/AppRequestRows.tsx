import Button from '@mui/material/Button';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type AppDecision, AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import type { WaitingApp } from '@/api/endpoints/home';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirmTurnDown } from '@/pages/devices/useConfirmTurnDown';
import { ListRow } from '@/components/rows/ListRow';

/** How many show before "Show all": a phone just set up can have dozens. */
const SHORT_LIST = 6;

/** A child's apps that wait for a parent, one row each. */
export function AppRequestRows({ apps }: { apps: WaitingApp[] }) {
  const { t } = useTranslation('users');
  const [all, setAll] = useState(false);
  const shown = all ? apps : apps.slice(0, SHORT_LIST);
  return (
    <>
      {shown.map((app) => (
        <AppRow key={app.package} app={app} />
      ))}
      {shown.length < apps.length && (
        <ListRow
          actions={
            <Button
              size="small"
              onClick={() => {
                setAll(true);
              }}
            >
              {t('child.apps_all')}
            </Button>
          }
        >
          {t('child.apps_more', { count: apps.length - shown.length })}
        </ListRow>
      )}
    </>
  );
}

function AppRow({ app }: { app: WaitingApp }) {
  const { t } = useTranslation(['users', 'away']);
  const confirmTurnDown = useConfirmTurnDown();
  const decide = useActionMutation({ mutationFn: awayApi.decideApps, invalidate: AWAY_INVALIDATE });
  const send = (decision: AppDecision) => {
    decide.mutate({
      deviceId: app.device_id,
      decisions: [{ package: app.package, decision }],
    });
  };
  const askBlock = async () => {
    if (await confirmTurnDown([app], app.person)) send('not_approved');
  };
  return (
    <ListRow
      hint={app.preloaded && t('away:apps.preloaded')}
      actions={
        <>
          <Button
            size="small"
            variant="contained"
            aria-label={t('child.allow_app_aria', { app: app.label })}
            disabled={decide.isPending}
            onClick={() => {
              send('approved');
            }}
          >
            {t('child.allow_app')}
          </Button>
          <Button
            size="small"
            color="error"
            aria-label={t('child.block_app_aria', { app: app.label })}
            disabled={decide.isPending}
            onClick={() => void askBlock()}
          >
            {t('child.block_app')}
          </Button>
        </>
      }
    >
      {t(app.preloaded ? 'child.has_app_waiting' : 'child.wants_app', { app: app.label })}
    </ListRow>
  );
}
