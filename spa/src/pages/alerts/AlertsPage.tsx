import MenuItem from '@mui/material/MenuItem';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import { type SafetyFinding, useSafetyFindingsQuery } from '@/api/endpoints/awayFromHome';
import { type EntityOption, useEntityLookups } from '@/api/endpoints/lookups';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useListParams } from '@/hooks/useListParams';

import { AlertGroup } from './AlertGroup';
import { AlertGroupList } from './AlertGroupList';
import { CHILD_PARAM, HANDLED, SHOW_PARAM } from './alertsPath';
import { isWaitingAlert } from './waitingAlert';

const EVERYONE = 'all';
const WAITING = 'waiting';

/** Every child's safety alerts, those that wait for a parent first (internal #771). */
export function AlertsPage() {
  const alerts = useSafetyFindingsQuery();
  const lookups = useEntityLookups();

  return (
    <QueryState query={lookups}>
      {({ users }) => (
        <QueryState query={alerts}>
          {(all) => <Alerts all={all} asOf={alerts.dataUpdatedAt} people={users} />}
        </QueryState>
      )}
    </QueryState>
  );
}

function Alerts({
  all,
  asOf,
  people,
}: {
  all: SafetyFinding[];
  asOf: number;
  people: EntityOption[];
}) {
  const { t } = useTranslation('away');
  const params = useListParams();
  const child = people.find((person) => String(person.id) === params.get(CHILD_PARAM));
  const showHandled = params.get(SHOW_PARAM) === HANDLED;

  const theirs = child ? all.filter((alert) => alert.user_id === child.id) : all;
  const waiting = AlertGroup.of(theirs.filter(isWaitingAlert));
  const groups = showHandled
    ? AlertGroup.of(theirs.filter((alert) => !isWaitingAlert(alert)))
    : waiting;
  const emptyText = () => {
    if (theirs.length === 0) return t('safety.alerts.none');
    return t(showHandled ? 'safety.alerts.none_handled' : 'safety.alerts.none_waiting');
  };

  return (
    <>
      <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 2 }}>
          <TextField
            select
            size="small"
            label={t('safety.alerts.filter.child')}
            value={child ? String(child.id) : EVERYONE}
            onChange={(event) => {
              params.update({
                [CHILD_PARAM]: event.target.value === EVERYONE ? null : event.target.value,
              });
            }}
            sx={{ minWidth: 160 }}
          >
            <MenuItem value={EVERYONE}>{t('safety.alerts.filter.everyone')}</MenuItem>
            {people.map((person) => (
              <MenuItem key={person.id} value={String(person.id)}>
                {person.label}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            select
            size="small"
            label={t('safety.alerts.filter.which')}
            value={showHandled ? HANDLED : WAITING}
            onChange={(event) => {
              params.update({ [SHOW_PARAM]: event.target.value === HANDLED ? HANDLED : null });
            }}
            sx={{ minWidth: 160 }}
          >
            <MenuItem value={WAITING}>
              {t('safety.alerts.filter.waiting', { number: waiting.length })}
            </MenuItem>
            <MenuItem value={HANDLED}>{t('safety.alerts.filter.handled')}</MenuItem>
          </TextField>
        </Stack>
        {groups.length === 0 && <Hint sx={{ mt: 2 }}>{emptyText()}</Hint>}
      </Paper>
      {groups.length > 0 && (
        <AlertGroupList
          groups={groups}
          label={t(showHandled ? 'safety.alerts.handled_aria' : 'safety.alerts.waiting_aria')}
          heading="h2"
          asOf={asOf}
        />
      )}
    </>
  );
}
