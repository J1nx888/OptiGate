import Alert from '@mui/material/Alert';
import Avatar from '@mui/material/Avatar';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  awayApi,
  type SafetyFinding,
  type SafetyFindingDetail,
} from '@/api/endpoints/awayFromHome';
import { ApiError } from '@/api/errors';
import { StatusChip } from '@/components/badges';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerText } from '@/i18n/useServerText';

import type { AlertGroup } from './AlertGroup';
import { AlertMarks } from './AlertMarks';
import { AlertTimes } from './AlertTimes';
import { AlertTitle } from './AlertTitle';
import { type MarkName, markOf, MARKS } from './marks';
import { OpenedAlert } from './OpenedAlert';
import { useAlertCache } from './useAlertCache';
import { useAlertDeletion } from './useAlertDeletion';
import { useAlertTimes } from './useAlertTimes';
import { usePhotoDeletion } from './usePhotoDeletion';
import { isWaitingAlert } from './waitingAlert';

/** Safety alerts, related ones as one (internal #771). A row says what kind they
 *  are, whose, who with and when; what was found is read by opening one. */
export function AlertGroupList({
  groups,
  label,
  heading,
  asOf,
}: {
  groups: AlertGroup[];
  label: string;
  /** What a row's title is on this page. */
  heading: 'h2' | 'h3';
  /** When the list was loaded, for "today" and "yesterday". */
  asOf: number;
}) {
  return (
    <Stack component="ul" spacing={1.5} aria-label={label} sx={{ listStyle: 'none', m: 0, p: 0 }}>
      {groups.map((group) => (
        <AlertGroupItem key={group.key} group={group} heading={heading} asOf={asOf} />
      ))}
    </Stack>
  );
}

/** Opening it opens its newest alert, and Events records that one only. */
function AlertGroupItem({
  group,
  heading,
  asOf,
}: {
  group: AlertGroup;
  heading: 'h2' | 'h3';
  asOf: number;
}) {
  const { t } = useTranslation('away');
  const serverText = useServerText();
  const cache = useAlertCache();
  const titleId = useId();
  const [detail, setDetail] = useState<SafetyFindingDetail | null>(null);
  const [marking, setMarking] = useState<MarkName | null>(null);
  const [saving, setSaving] = useState(false);
  const listed = group.find(detail?.id);

  const open = useMutation({
    mutationFn: ({ id, device_id }: SafetyFinding) =>
      awayApi.openSafetyFinding({ deviceId: device_id, alertId: id }),
    onSuccess: (alert) => {
      setDetail(alert);
      cache.change([alert.id], () => ({ opened: true }));
    },
    onSettled: cache.reload,
  });
  const photos = usePhotoDeletion({
    name: group.name,
    onDeleted: (alertIds) => {
      setDetail((alert) => (alert && alertIds.includes(alert.id) ? withoutPhoto(alert) : alert));
    },
  });
  const ids = group.alerts.map(({ id }) => id);
  const mark = useActionMutation({
    // Pending lasts until everything is reloaded; the buttons wait only for the answer.
    mutationFn: async (name: MarkName) => {
      setSaving(true);
      try {
        return await awayApi.markSafetyFindings({ ids, ...MARKS[name] });
      } finally {
        setSaving(false);
      }
    },
    onSuccess: (_result, name) => {
      cache.change(ids, () => ({ ...MARKS[name], opened: true }));
      setMarking(null);
      if (detail) void photos.askAfterMark(group.alerts, detail);
    },
  });
  const deletion = useAlertDeletion();

  const unopened = group.alerts.filter((alert) => !alert.opened);
  const busy = open.isPending || saving || deletion.pending;

  return (
    <Paper component="li" variant="outlined" sx={{ p: 2 }}>
      <Stack direction="row" useFlexGap sx={{ gap: 1.5, alignItems: 'center', flexWrap: 'wrap' }}>
        <Initial group={group} />
        <Box sx={{ flex: 1, minWidth: 180, overflowWrap: 'anywhere' }}>
          <Typography
            id={titleId}
            variant="subtitle1"
            component={heading}
            sx={{ fontWeight: 500, lineHeight: 1.4 }}
          >
            <AlertTitle group={group} />
          </Typography>
          <Whose group={group} asOf={asOf} />
        </Box>
        <Marks group={group} />
        <Button
          variant="outlined"
          size="small"
          aria-expanded={listed !== undefined}
          aria-describedby={titleId}
          disabled={busy}
          onClick={() => {
            setMarking(null);
            if (listed) setDetail(null);
            else open.mutate(group.newest);
          }}
        >
          {listed ? t('safety.alerts.close') : t('safety.alerts.open')}
        </Button>
      </Stack>
      {open.isError && (
        <Alert severity="error" sx={{ mt: 1.5 }}>
          {serverText(ApiError.from(open.error))}
        </Alert>
      )}
      {deletion.failed && (
        <Alert severity="error" sx={{ mt: 1.5 }}>
          {t('safety.alerts.delete_alert.failed')}
        </Alert>
      )}
      {/* An open picture says so itself. */}
      {photos.failed && !(listed && detail?.photo) && (
        <Alert severity="error" sx={{ mt: 1.5 }}>
          {t('safety.alerts.other.delete_failed')}
        </Alert>
      )}
      {detail && listed && (
        <Stack role="region" aria-labelledby={titleId} spacing={2} sx={{ mt: 2 }}>
          {group.alerts.length > 1 && (
            <AlertTimes
              group={group}
              asOf={asOf}
              shown={listed}
              busy={busy}
              onShow={(alert) => {
                open.mutate(alert);
              }}
            />
          )}
          <OpenedAlert
            key={detail.id}
            alert={detail}
            name={group.name}
            deviceId={listed.device_id}
            device={listed.device}
            deletion={{
              ask: () => photos.ask(listed, detail),
              pending: photos.pending,
              failed: photos.failed,
            }}
          />
          <AlertMarks
            group={group}
            unopened={unopened.length}
            asking={marking}
            busy={busy}
            onMark={(name) => {
              if (unopened.length > 0 && marking === null) setMarking(name);
              else mark.mutate(name);
            }}
            onOpenFirst={() => {
              setMarking(null);
              const [next] = unopened;
              if (next) open.mutate(next);
            }}
            onDelete={() => {
              void deletion.ask(group.alerts, unopened.length);
            }}
          />
        </Stack>
      )}
    </Paper>
  );
}

/** As the box has it after "Reviewed, delete now": a new alert counts as reviewed. */
function withoutPhoto(alert: SafetyFindingDetail): SafetyFindingDetail {
  return alert.photo ? { ...alert, photo: { ...alert.photo, state: 'deleted' } } : alert;
}

function Initial({ group }: { group: AlertGroup }) {
  return (
    <Avatar
      aria-hidden
      sx={
        group.selfHarm
          ? { bgcolor: 'error.main', color: 'error.contrastText' }
          : { bgcolor: 'action.selected', color: 'text.primary' }
      }
    >
      {group.name.charAt(0).toLocaleUpperCase()}
    </Avatar>
  );
}

/** Whose phone, what they were found in when there are several, and when. */
function Whose({ group, asOf }: { group: AlertGroup; asOf: number }) {
  const { t } = useTranslation('away');
  const times = useAlertTimes(asOf);
  const { devices, name } = group;
  const several = group.alerts.length > 1;
  // "Ava's phone" already says whose it is.
  const child = devices.every((device) => device.includes(name)) ? [] : [name];
  const media = several ? group.media.map((medium) => t(`safety.alerts.media.${medium}`)) : [];

  return (
    <Hint>
      {[...child, ...devices, ...media, times.of(group)].join(', ')}
      {group.newest.kind === 'deleted_unscanned' && `. ${t('safety.alerts.usually_nothing')}`}
    </Hint>
  );
}

function Marks({ group }: { group: AlertGroup }) {
  const { t } = useTranslation('away');
  const waiting = group.alerts.some(isWaitingAlert);
  const marks = new Set(group.alerts.map(markOf));
  // Why one that was dealt with still waits.
  const waitsForPicture = waiting && group.alerts.every((alert) => alert.state !== 'new');

  return (
    <>
      {group.selfHarm && waiting && (
        <StatusChip tone="blocked" label={t('safety.alerts.look_first')} />
      )}
      {[...marks].map(
        (name) =>
          name !== null && (
            <Chip key={name} size="small" label={t(`safety.alerts.state.${name}`)} />
          ),
      )}
      {waitsForPicture && (
        <Chip size="small" color="primary" label={t('safety.alerts.picture_here')} />
      )}
    </>
  );
}
