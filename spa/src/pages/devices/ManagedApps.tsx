import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  type AppDecision,
  awayApi,
  type ManagedAppItem,
  type ManagedApps,
} from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

import { AppName } from './AppName';
import { ApprovalsSwitch } from './ApprovalsSwitch';
import { useConfirmTurnDown } from './useConfirmTurnDown';
import { isWaitingApp } from './waitingApp';
import { WaitingApps } from './WaitingApps';

/** Install approvals on the device page's Manage card (internal #214 Phase 2
 *  slice 3): the phone's apps waiting for a parent, the decided ones, and
 *  the person's switch. Answering is allowed from away (the ntfy alert
 *  reaches a parent anywhere); the switch is at home only. */
export function ManagedAppsSection({ deviceId, apps }: { deviceId: number; apps: ManagedApps }) {
  const { t } = useTranslation('away');
  const confirmTurnDown = useConfirmTurnDown();
  const decide = useActionMutation({ mutationFn: awayApi.decideApps, invalidate: AWAY_INVALIDATE });
  const busy = decide.isPending;

  if (!apps.person) {
    return <Hint>{t('apps.no_person')}</Hint>;
  }

  const person = apps.person.name;
  const pending = apps.apps.filter(isWaitingApp);
  const decided = apps.apps.filter((app) => app.decision !== null);
  const always = apps.apps.filter((app) => !app.pausable);

  const send = (decisions: { package: string; decision: AppDecision }[]) => {
    decide.mutate({ deviceId, decisions });
  };
  const askTurnDown = async (app: ManagedAppItem) => {
    if (await confirmTurnDown([app], person)) {
      send([{ package: app.package, decision: 'not_approved' }]);
    }
  };

  return (
    <Stack spacing={1.5}>
      <Typography variant="subtitle1" component="h3">
        {t('apps.title', { name: person })}
      </Typography>
      <ApprovalsSwitch deviceId={deviceId} person={person} on={apps.on} />

      {apps.on && apps.apps.length === 0 && <Hint>{t('apps.no_report')}</Hint>}

      {apps.on && pending.length > 0 && (
        <WaitingApps pending={pending} person={person} busy={busy} send={send} />
      )}

      {decided.length > 0 && (
        <Table size="small" aria-label={t('apps.decided_aria', { name: person })}>
          <TableHead>
            <TableRow>
              <TableCell>{t('apps.app')}</TableCell>
              <TableCell>{t('apps.decision')}</TableCell>
              <TableCell />
            </TableRow>
          </TableHead>
          <TableBody>
            {decided.map((app) => (
              <TableRow key={app.package}>
                <TableCell>
                  <AppName app={app} />
                </TableCell>
                <TableCell>
                  {t(app.decision === 'approved' ? 'apps.approved' : 'apps.not_approved')}
                </TableCell>
                <TableCell align="right">
                  {app.decision === 'approved' ? (
                    <Button
                      size="small"
                      color="error"
                      disabled={busy || !app.pausable}
                      onClick={() => void askTurnDown(app)}
                    >
                      {t('apps.not_approve')}
                    </Button>
                  ) : (
                    <Button
                      size="small"
                      disabled={busy}
                      onClick={() => {
                        send([{ package: app.package, decision: 'approved' }]);
                      }}
                    >
                      {t('apps.approve')}
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {always.length > 0 && (
        <Hint>{t('apps.always', { apps: always.map((app) => app.label).join(', ') })}</Hint>
      )}
    </Stack>
  );
}
