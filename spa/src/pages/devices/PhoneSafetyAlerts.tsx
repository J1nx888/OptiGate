import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useSafetyFindingsQuery } from '@/api/endpoints/awayFromHome';
import { StatusChip } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { AlertGroup } from '@/pages/alerts/AlertGroup';
import { AlertGroupList } from '@/pages/alerts/AlertGroupList';
import { useAlertDeletion } from '@/pages/alerts/useAlertDeletion';
import { isWaitingAlert } from '@/pages/alerts/waitingAlert';

import { SAFETY_ALERTS } from './sections';

/** How many waiting alerts show before "Show all": the rest of the page stays in reach. */
const WAITING_SHOWN = 3;

/** The phone's safety alerts still needing a parent, at the top of its page
 *  (internal #684). */
export function WaitingSafetyAlerts({ deviceId }: { deviceId: number }) {
  const { t } = useTranslation(['away', 'common']);
  const query = useSafetyFindingsQuery(deviceId);
  const groups = AlertGroup.of((query.data ?? []).filter(isWaitingAlert));
  const count = groups.length;

  return (
    <SectionCard
      id={SAFETY_ALERTS}
      title={t('safety.alerts.title')}
      actions={
        count > 0 && <StatusChip tone="blocked" label={t('safety.alerts.to_review', { count })} />
      }
    >
      {/* Alerts not loaded must not read as none. One line while they load: the
          page's spinner is tall, and would move what a link scrolls to. */}
      {query.isPending ? (
        <Hint>{t('common:status.loading')}</Hint>
      ) : (
        <QueryState query={query}>
          {(alerts) =>
            count > 0 ? (
              <NewestFew groups={groups} asOf={query.dataUpdatedAt} />
            ) : (
              <Hint>
                {t(alerts.length === 0 ? 'safety.alerts.none' : 'safety.alerts.none_waiting')}
              </Hint>
            )
          }
        </QueryState>
      )}
    </SectionCard>
  );
}

function NewestFew({ groups, asOf }: { groups: AlertGroup[]; asOf: number }) {
  const { t } = useTranslation('away');
  const [all, setAll] = useState(false);

  return (
    <>
      <AlertGroupList
        groups={all ? groups : groups.slice(0, WAITING_SHOWN)}
        label={t('safety.alerts.waiting_aria')}
        heading="h3"
        asOf={asOf}
      />
      {groups.length > WAITING_SHOWN && (
        <Box>
          <Button
            size="small"
            aria-expanded={all}
            onClick={() => {
              setAll(!all);
            }}
          >
            {all
              ? t('safety.alerts.show_fewer')
              : t('safety.alerts.show_all', { count: groups.length })}
          </Button>
        </Box>
      )}
    </>
  );
}

/** The alerts a parent already handled, folded away; they can be cleared
 *  together (owner, 2026-11-29). */
export function HandledSafetyAlerts({ deviceId }: { deviceId: number }) {
  const { t } = useTranslation('away');
  const query = useSafetyFindingsQuery(deviceId);
  const [unfolded, setUnfolded] = useState(false);
  const clearing = useAlertDeletion();
  const handled = (query.data ?? []).filter((alert) => !isWaitingAlert(alert));

  if (handled.length === 0) return null;

  return (
    <>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button
          size="small"
          aria-expanded={unfolded}
          onClick={() => {
            setUnfolded(!unfolded);
          }}
        >
          {unfolded
            ? t('safety.alerts.hide_handled')
            : t('safety.alerts.show_handled', { count: handled.length })}
        </Button>
        <Button
          size="small"
          color="error"
          disabled={clearing.pending}
          onClick={() => {
            void clearing.askToClear(deviceId, handled);
          }}
        >
          {t('safety.alerts.clear')}
        </Button>
      </Stack>
      {clearing.failed && <Alert severity="error">{t('safety.alerts.delete_alert.failed')}</Alert>}
      {unfolded && (
        <AlertGroupList
          groups={AlertGroup.of(handled)}
          label={t('safety.alerts.handled_aria')}
          heading="h3"
          asOf={query.dataUpdatedAt}
        />
      )}
    </>
  );
}
