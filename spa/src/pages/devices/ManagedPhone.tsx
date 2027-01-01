import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import { useQueryClient } from '@tanstack/react-query';
import { type ReactNode, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type EnrolmentCode,
  type ManagedHeartbeat,
  type ManagedPhone,
} from '@/api/endpoints/awayFromHome';
import { type DeviceDetail, deviceKeys, useDeviceQuery } from '@/api/endpoints/devices';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { SetupKitLinks } from './away/SetupKit';

const QR_SIZE = 240;
// How often the QR code's dialog asks whether the phone has scanned it.
const ENROLMENT_CHECK_MS = 5_000;
// The box's refusal of a code for a phone the app manages already.
const REPLACES_PHONE = 'managed.replaces_phone';
// Before the code: what the phone and the computer need first.
const PREPARE_STEPS = [
  'managed.dialog.prep_supervision',
  'managed.dialog.prep_accounts',
  'managed.dialog.prep_debugging',
  'managed.dialog.prep_kit',
] as const;
// With the code: the app on the phone.
const ENROLMENT_STEPS = [
  'managed.dialog.step_recovery',
  'managed.dialog.step_scan',
  'managed.dialog.step_account_back',
] as const;

/** Settings can show a device owner as Unrestricted while deep sleep
 *  still holds its reports back, so both are said (internal #446). */
const batteryText = (heartbeat: ManagedHeartbeat) => {
  if (!heartbeat.battery_unrestricted) return 'managed.battery_saver';
  if (heartbeat.doze_exempt === false) return 'managed.battery_doze';
  return 'managed.battery_ok';
};

/** What the OptiGate app last reported for a managed phone (internal #214 Phase 2). */
export function ManagedPhoneTable({ managed }: { managed: ManagedPhone }) {
  const { t } = useTranslation('away');
  const heartbeat = managed.heartbeat;
  const rows: [string, ReactNode][] = [
    [
      t('managed.protection'),
      managed.protection ? t(`managed.protection_${managed.protection}`) : t('managed.no_report'),
    ],
    [t('managed.last_report'), <Timestamp value={managed.heartbeat_at} empty={t('card.never')} />],
    [t('managed.app_version'), managed.app_version],
    [
      t('managed.battery'),
      heartbeat ? t(batteryText(heartbeat), { percent: heartbeat.battery_percent }) : '',
    ],
    [
      t('managed.recovery'),
      managed.recovery_set_at ? (
        <Timestamp value={managed.recovery_set_at} />
      ) : (
        t('managed.recovery_not_set')
      ),
    ],
    [t('managed.enrolled'), <Timestamp value={managed.enrolled_at} />],
  ];
  return (
    <Table size="small" aria-label={t('managed.aria')} sx={{ maxWidth: 520 }}>
      <TableBody>
        {rows.map(([label, value]) => (
          <TableRow key={label}>
            <TableCell component="th" scope="row">
              {label}
            </TableCell>
            <TableCell>{value}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Steps({ steps }: { steps: typeof PREPARE_STEPS | typeof ENROLMENT_STEPS }) {
  const { t } = useTranslation('away');
  return (
    <Box component="ol" sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
      {steps.map((step) => (
        <li key={step}>{t(step)}</li>
      ))}
    </Box>
  );
}

/** Putting the OptiGate app on a phone: first what to do before scanning,
 *  with the setup kit, then the one-time code, made only when the parent
 *  asks for it so its time isn't spent on the earlier steps. The code lives
 *  only here: closing unmounts the dialog, so the token is gone from the
 *  page, and a reply that arrives after closing is dropped with it. */
export function EnrolmentDialog({
  deviceId,
  name,
  appReady,
  onClose,
}: {
  deviceId: number;
  name: string;
  appReady: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('away');
  const titleId = useId();
  const confirm = useConfirm();
  const [code, setCode] = useState<EnrolmentCode | null>(null);
  // When the phone that the code replaces was set up; null for a new one.
  const [replaced, setReplaced] = useState<string | null>(null);
  const enrol = useActionMutation({
    mutationFn: awayApi.enrolmentCode,
    onSuccess: (result: EnrolmentCode) => {
      setCode(result);
    },
    onError: (error) => {
      if (error.code !== REPLACES_PHONE) return false;
      void askReplace();
      return true;
    },
  });
  // Another parent may have set it up since this page was read (internal #819).
  const askReplace = async () => {
    const ok = await confirm({
      title: t('managed.replace_confirm.title', { name }),
      body: t('managed.replace_confirm.body'),
      points: [t('managed.replace_confirm.point_1'), t('managed.replace_confirm.point_2')],
      confirmLabel: t('managed.replace_confirm.confirm'),
    });
    if (!ok) return;
    const now = await device.refetch();
    setReplaced(now.data?.away.managed?.enrolled_at ?? null);
    enrol.mutate({ deviceId, replace: true });
  };
  // While the code is shown, the device is read again until the phone has
  // used it, so the dialog and the page behind it both show the phone set up.
  const queryClient = useQueryClient();
  const enrolledAt = queryClient.getQueryData<DeviceDetail>(deviceKeys.detail(deviceId))?.away
    .managed?.enrolled_at;
  const enrolled = code !== null && Boolean(enrolledAt) && enrolledAt !== replaced;
  const device = useDeviceQuery(deviceId, code && !enrolled ? ENROLMENT_CHECK_MS : false);
  const close = () => {
    // The phone may finish after the last check: the page reads it again.
    for (const queryKey of AWAY_INVALIDATE) void queryClient.invalidateQueries({ queryKey });
    onClose();
  };
  return (
    <Dialog open onClose={close} aria-labelledby={titleId} fullWidth maxWidth="sm">
      <DialogTitle id={titleId}>{t('managed.dialog.title', { name })}</DialogTitle>
      <DialogContent>
        {code === null ? (
          <Stack spacing={2}>
            <Steps steps={PREPARE_STEPS} />
            <SetupKitLinks appReady={appReady} />
            <Typography>{t('managed.dialog.ready')}</Typography>
          </Stack>
        ) : enrolled ? (
          <Alert severity="success">{t('managed.dialog.enrolled', { name })}</Alert>
        ) : (
          <Stack spacing={2}>
            <Steps steps={ENROLMENT_STEPS} />
            <Box sx={{ display: 'flex', justifyContent: 'center' }}>
              <img src={code.qr} alt={t('managed.dialog.alt')} width={QR_SIZE} height={QR_SIZE} />
            </Box>
            <Alert severity="warning">
              {t('managed.dialog.expires')} <Timestamp value={code.expires_at} />
            </Alert>
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        {code === null ? (
          <>
            <Button onClick={close}>{t('managed.dialog.close')}</Button>
            <Button
              variant="contained"
              disabled={enrol.isPending}
              onClick={() => {
                enrol.mutate({ deviceId, replace: false });
              }}
            >
              {t('managed.dialog.show_qr')}
            </Button>
          </>
        ) : (
          <Button variant="contained" onClick={close}>
            {t('qr.done')}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
