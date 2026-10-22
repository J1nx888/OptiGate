import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import {
  type DeviceDetail,
  devicesApi,
  type DeviceUpdate,
  useDeviceQuery,
} from '@/api/endpoints/devices';
import { BackLink } from '@/components/BackLink';
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { QueryState } from '@/components/QueryState';
import { ScheduleReachCard } from '@/components/ScheduleReachCard';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { AssignmentPicker } from './AssignmentPicker';
import { DEVICE_INVALIDATE, RICH } from './shared';

/** One device's page (legacy /devices/<id>). */
export function DeviceDetailPage() {
  const { t } = useTranslation('devices');
  const deviceId = Number(useParams().deviceId);
  const query = useDeviceQuery(deviceId);
  return (
    <>
      <BackLink listPath="/devices" listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} listPath="/devices" listLabel={t('back_all')} />
      ) : (
        <QueryState query={query}>{(d) => <DeviceCards key={d.device.id} data={d} />}</QueryState>
      )}
    </>
  );
}

function DeviceCards({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const d = data.device;
  const dash = t('none');
  return (
    <>
      <Typography variant="h5" component="h1" sx={{ mb: 1 }}>
        {d.label ?? t('unnamed')}
      </Typography>
      <Table size="small" aria-label={t('detail.info_aria')} sx={{ mb: 2, maxWidth: 520 }}>
        <TableBody>
          <TableRow>
            <TableCell component="th" scope="row">
              {t('columns.mac')}
            </TableCell>
            <TableCell>
              <code>{d.mac_address}</code>
            </TableCell>
          </TableRow>
          <TableRow>
            <TableCell component="th" scope="row">
              {t('columns.ip')}
            </TableCell>
            <TableCell>{d.current_ip ?? dash}</TableCell>
          </TableRow>
          <TableRow>
            <TableCell component="th" scope="row">
              {t('columns.last_seen')}
            </TableCell>
            <TableCell>
              <Timestamp value={d.network_last_seen} empty={t('detail.never')} />
            </TableCell>
          </TableRow>
          <TableRow>
            <TableCell component="th" scope="row">
              {t('columns.seen_via')}
            </TableCell>
            <TableCell>{d.binding_source ?? dash}</TableCell>
          </TableRow>
        </TableBody>
      </Table>
      {/* An ignored device (or one in an Ignore-mode group) can't be paused:
          BYPASS outranks a pause (internal #77). */}
      {!d.effective_ignored && <DevicePauseCard id={d.id} pausedAt={d.paused_at} />}
      <ScheduleReachCard
        target="device"
        name={d.label ?? d.mac_address}
        from={`device:${String(d.id)}`}
        blocking={data}
        tableId="deviceSchedulesTable"
        ignored={d.effective_ignored}
      />
      <DeviceSettingsCard data={data} />
    </>
  );
}

function DevicePauseCard({ id, pausedAt }: { id: number; pausedAt: string | null }) {
  const { t } = useTranslation('devices');
  const pause = useActionMutation({ mutationFn: devicesApi.pause, invalidate: DEVICE_INVALIDATE });
  const resume = useActionMutation({
    mutationFn: devicesApi.resume,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <SectionCard title={t('detail.pause_title')}>
      {pausedAt ? (
        <>
          <Hint>
            <Trans
              t={t}
              i18nKey="detail.paused_since"
              components={{ ...RICH, time: <Timestamp value={pausedAt} /> }}
            />
          </Hint>
          <div>
            <Button
              disabled={resume.isPending}
              onClick={() => {
                resume.mutate(id);
              }}
            >
              {t('actions.resume')}
            </Button>
          </div>
        </>
      ) : (
        <>
          <Hint>{t('detail.pause_hint')}</Hint>
          <div>
            <Button
              variant="contained"
              color="error"
              disabled={pause.isPending}
              onClick={() => {
                pause.mutate(id);
              }}
            >
              {t('detail.pause')}
            </Button>
          </div>
        </>
      )}
    </SectionCard>
  );
}

function DeviceSettingsCard({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const d = data.device;
  const form = useForm<DeviceUpdate>({
    defaultValues: {
      label: d.label ?? '',
      assignment: data.assignment,
      bump_enabled: d.bump_enabled,
      bypass_login: d.bypass_login,
    },
  });
  const save = useActionMutation({ mutationFn: devicesApi.update, invalidate: DEVICE_INVALIDATE });
  return (
    <SectionCard title={t('detail.settings_title')}>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('detail.settings_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id: d.id, ...v });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="label"
          size="small"
          label={t('add.label')}
          placeholder={t('add.label_placeholder')}
          sx={{ maxWidth: 360 }}
        />
        <Controller
          control={form.control}
          name="assignment"
          render={({ field }) => (
            <AssignmentPicker
              options={data.assignment_options}
              value={field.value}
              onChange={field.onChange}
            />
          )}
        />
        <Controller
          control={form.control}
          name="bump_enabled"
          render={({ field }) => (
            <FormControlLabel
              label={t('detail.bump')}
              control={
                <Checkbox
                  checked={field.value}
                  onChange={async (e) => {
                    const checked = e.target.checked;
                    // Ticking it asks about the CA certificate first, and
                    // stays unticked if cancelled (the classic confirm).
                    if (checked) {
                      const ok = await confirm({
                        title: t('detail.bump_confirm_title'),
                        body: t('detail.bump_confirm'),
                        confirmLabel: t('detail.bump_confirm_ok'),
                        destructive: false,
                      });
                      if (!ok) return;
                    }
                    field.onChange(checked);
                  }}
                />
              }
            />
          )}
        />
        <Controller
          control={form.control}
          name="bypass_login"
          render={({ field }) => (
            <FormControlLabel
              label={t('detail.bypass')}
              control={
                <Checkbox
                  checked={field.value}
                  onChange={(e) => {
                    field.onChange(e.target.checked);
                  }}
                />
              }
            />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('detail.save')}
          </Button>
        </div>
      </Stack>
      <Hint>
        <Trans t={t} i18nKey="detail.hint" components={RICH} />
      </Hint>
    </SectionCard>
  );
}
