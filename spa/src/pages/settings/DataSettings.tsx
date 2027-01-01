import { faDownload } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';
import FormControl from '@mui/material/FormControl';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormLabel from '@mui/material/FormLabel';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { type QueryKey, useMutation } from '@tanstack/react-query';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { saveFile } from '@/api/download';
import { deviceKeys } from '@/api/endpoints/devices';
import { reportKeys } from '@/api/endpoints/report';
import {
  type BackupFile,
  type BackupKind,
  type RestoreInput,
  type RestorePreview,
  type SettingsView,
  settingsApi,
  type StaleDevice,
} from '@/api/endpoints/settings';
import { userKeys } from '@/api/endpoints/users';
import type { ApiError } from '@/api/errors';
import { AppLink } from '@/components/AppLink';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { StatusChip } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { type Column, DataTable } from '@/components/DataTable';
import { FileField } from '@/components/FileField';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { useServerText } from '@/i18n/useServerText';
import { useNameList } from '@/pages/integrations/layout/useNameList';
import { pushNotice } from '@/stores/noticeStore';

import { RICH, SETTINGS_INVALIDATE } from './shared';

const CSV_TYPES = '.csv,text/csv';
const ZIP_TYPES = '.zip';
// Ten years, the most the dashboard takes (settings_cards.py MAX_STALE_DAYS).
const MAX_STALE_DAYS = 3650;
// Adding or removing devices (and relinking their bindings) changes the
// device lists, the people pages and the Report's device names (internal #463).
const DATA_INVALIDATE = [...SETTINGS_INVALIDATE, deviceKeys.all, userKeys.all, reportKeys.all];
/** The empty key matches every query. */
const EVERY_QUERY: QueryKey = [];

/** Many devices at once, from a CSV file. */
export function ImportDevicesSetting() {
  const { t } = useTranslation('settings');
  const [file, setFile] = useState<File | null>(null);
  const importCsv = useActionMutation({
    mutationFn: settingsApi.importDevices,
    invalidate: DATA_INVALIDATE,
    onSuccess: () => {
      setFile(null);
    },
  });
  return (
    <>
      <Hint>{t('data.import_summary')}</Hint>
      <MoreDetails>
        <Hint>
          <Trans
            t={t}
            i18nKey="data.import_hint"
            components={{ ...RICH, a: <AppLink to="/devices" /> }}
          />
        </Hint>
      </MoreDetails>
      <Stack
        component="form"
        aria-label={t('data.import_title')}
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ alignItems: { sm: 'center' } }}
        onSubmit={(e) => {
          e.preventDefault();
          if (file) importCsv.mutate(file);
        }}
      >
        <FileField label={t('data.csv_file')} accept={CSV_TYPES} file={file} onChange={setFile} />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            disabled={!file}
            busy={importCsv.isPending}
            busyLabel={t('data.importing')}
          >
            {t('data.import')}
          </BusyButton>
        </div>
      </Stack>
    </>
  );
}

/** After how many days without a sign of life a device counts as gone. */
export function OldDevicesDays({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const { device_stale_days: days } = data.devices;
  const form = useForm<{ device_stale_days: string }>({
    defaultValues: { device_stale_days: days === null ? '' : String(days) },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['device_stale_days']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveStaleDays,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <>
      <Hint>{t('data.stale_summary')}</Hint>
      <MoreDetails>
        <Hint>{t('data.stale_hint')}</Hint>
      </MoreDetails>
      <Stack
        component="form"
        aria-label={t('data.stale_title')}
        direction="row"
        spacing={1}
        noValidate
        sx={{ alignItems: 'flex-start' }}
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            const raw = values.device_stale_days.trim();
            save.mutate(raw ? Number(raw) : null);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="device_stale_days"
          type="number"
          label={t('data.stale_days')}
          helperText={t('data.stale_days_hint')}
          slotProps={{ htmlInput: { min: 1, max: MAX_STALE_DAYS, step: 1 } }}
          rules={{
            validate: (v) =>
              v.trim() === '' ||
              (/^\d+$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= MAX_STALE_DAYS) ||
              t('data.stale_days_invalid'),
          }}
          sx={{ width: 200 }}
        />
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('data.save')}
        </Button>
      </Stack>
    </>
  );
}

/** The devices not seen for that long, and removing them. */
export function OldDevices({ data }: { data: SettingsView }) {
  const { t } = useTranslation(['settings', 'common']);
  const confirm = useConfirm();
  const { device_stale_days: days, stale_devices: stale } = data.devices;
  const cleanup = useActionMutation({
    mutationFn: settingsApi.cleanupStale,
    invalidate: DATA_INVALIDATE,
  });
  const columns: Column<StaleDevice>[] = [
    {
      id: 'mac',
      header: t('data.columns.mac'),
      cell: (d) => <code>{d.mac_address}</code>,
      sortKind: 'text',
      sortValue: (d) => d.mac_address,
    },
    {
      id: 'label',
      header: t('data.columns.label'),
      cell: (d) => d.label ?? '',
      sortKind: 'text',
      sortValue: (d) => d.label,
    },
    {
      id: 'assigned',
      header: t('data.columns.assigned'),
      cell: (d) =>
        d.assignment.kind === 'ignored' ? (
          <StatusChip tone="pending" label={t('data.ignored')} />
        ) : d.assignment.kind === 'none' ? (
          <em>{t('data.unassigned')}</em>
        ) : (
          d.assignment.label
        ),
      sortKind: 'text',
      sortValue: (d) => ('label' in d.assignment ? d.assignment.label : d.assignment.kind),
    },
    {
      id: 'seen',
      header: t('data.columns.last_seen'),
      cell: (d) => <Timestamp value={d.network_last_seen} />,
      sortKind: 'date',
      sortValue: (d) => d.network_last_seen,
    },
    {
      id: 'actions',
      header: '',
      cell: (d) => (
        <Button size="small" component={RouterLink} to={`/devices/${String(d.id)}`}>
          {t('data.manage')}
        </Button>
      ),
    },
  ];
  return (
    <>
      <Hint>
        <Trans
          t={t}
          i18nKey="data.stale_count"
          count={stale.length}
          values={{ days }}
          components={RICH}
        />
      </Hint>
      {stale.length > 0 && (
        <DataTable
          tableId="staleDevicesTable"
          ariaLabel={t('data.stale_aria')}
          columns={columns}
          rows={stale}
          getRowId={(d) => d.id}
          emptyText={t('data.stale_empty')}
        />
      )}
      <div>
        <BusyButton
          variant="contained"
          color="error"
          disabled={!stale.length}
          busy={cleanup.isPending}
          busyLabel={t('data.cleaning')}
          onClick={async () => {
            const ok = await confirm({
              body: t('data.cleanup_confirm'),
              confirmLabel: t('common:actions.delete'),
            });
            if (ok) cleanup.mutate();
          }}
        >
          {t('data.cleanup', { count: stale.length })}
        </BusyButton>
      </div>
    </>
  );
}

/** The server's own minimum (services/settings_backup.BACKUP_PASSPHRASE_MIN_LENGTH). */
const PASSPHRASE_MIN_LENGTH = 12;
const FULL: BackupKind = 'full';
const CONFIG_ONLY: BackupKind = 'config';

interface BackupForm {
  kind: BackupKind;
  passphrase: string;
  passphrase_confirm: string;
  admin_password: string;
}

/** Makes a backup. A full one encrypts its secrets with a
 *  passphrase; either kind asks for the admin password again (internal #176). */
export function BackupDownload() {
  const { t } = useTranslation('settings');
  const form = useForm<BackupForm>({
    defaultValues: { kind: FULL, passphrase: '', passphrase_confirm: '', admin_password: '' },
  });
  const full = form.watch('kind') === FULL;
  const fieldErrors = useServerFieldErrors(form.setError, ['passphrase', 'admin_password']);
  const download = useMutation<BackupFile, ApiError, BackupForm>({
    mutationFn: ({ kind, passphrase, admin_password }) =>
      settingsApi.downloadBackup({
        kind,
        admin_password,
        passphrase: kind === FULL ? passphrase : '',
      }),
    onSuccess: (file, { kind }) => {
      saveFile(file);
      // Neither secret stays in the page once the file is made.
      form.reset({ kind, passphrase: '', passphrase_confirm: '', admin_password: '' });
      pushNotice({
        code: 'client.backup_downloaded',
        text: kind === FULL ? t('data.backup_done_full') : t('data.backup_done'),
        params: {},
        level: 'success',
      });
    },
    onError: (error) => {
      if (!fieldErrors(error)) {
        pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
      }
    },
  });
  return (
    <AtHomeOnly>
      <Hint>{t('data.backup_summary')}</Hint>
      <MoreDetails>
        <Hint>{t('data.backup_hint')}</Hint>
      </MoreDetails>
      <Stack
        component="form"
        aria-label={t('data.download_title')}
        spacing={2}
        noValidate
        sx={{ maxWidth: 560 }}
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            download.mutate(values);
          })(e)
        }
      >
        <FormControl>
          <FormLabel id="backup-kind-label">{t('data.kind_label')}</FormLabel>
          <Controller
            name="kind"
            control={form.control}
            render={({ field }) => (
              <RadioGroup aria-labelledby="backup-kind-label" {...field}>
                <FormControlLabel value={FULL} control={<Radio />} label={t('data.kind_full')} />
                <Hint sx={{ ml: 4, mt: -0.5 }}>{t('data.kind_full_hint')}</Hint>
                <FormControlLabel
                  value={CONFIG_ONLY}
                  control={<Radio />}
                  label={t('data.kind_config')}
                />
                <Hint sx={{ ml: 4, mt: -0.5 }}>{t('data.kind_config_hint')}</Hint>
              </RadioGroup>
            )}
          />
        </FormControl>
        {full && (
          <>
            <RhfTextField
              control={form.control}
              name="passphrase"
              type="password"
              label={t('data.passphrase')}
              autoComplete="new-password"
              helperText={t('data.passphrase_hint', { count: PASSPHRASE_MIN_LENGTH })}
              rules={{
                validate: (v, values) =>
                  v.length < PASSPHRASE_MIN_LENGTH
                    ? t('data.passphrase_short', { count: PASSPHRASE_MIN_LENGTH })
                    : v === values.admin_password
                      ? t('data.passphrase_same_as_admin')
                      : true,
              }}
            />
            <RhfTextField
              control={form.control}
              name="passphrase_confirm"
              type="password"
              label={t('data.passphrase_confirm')}
              autoComplete="new-password"
              rules={{
                validate: (v, values) => v === values.passphrase || t('data.passphrase_mismatch'),
              }}
            />
          </>
        )}
        <RhfTextField
          control={form.control}
          name="admin_password"
          type="password"
          label={t('data.admin_password')}
          autoComplete="current-password"
          helperText={t('data.admin_password_hint')}
          rules={{ required: t('data.admin_password_required') }}
        />
        <Hint>
          <Trans t={t} i18nKey="data.backup_warning" components={RICH} />
        </Hint>
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            startIcon={<FontAwesomeIcon icon={faDownload} />}
            busy={download.isPending}
            busyLabel={t('data.downloading')}
          >
            {t('data.download')}
          </BusyButton>
        </div>
      </Stack>
    </AtHomeOnly>
  );
}

/** What a restore will do, one line each: the managed phones it cuts off and
 *  those it leaves as they are (internal #819), then to the integration switches:
 *  every household switch it flips, then who each is switched on or off for,
 *  then the integrations it leaves out because this install hasn't got them. */
function useRestorePoints() {
  const { t } = useTranslation('settings');
  const nameList = useNameList();
  return ({ changes, phones, carries_switches, skipped }: RestorePreview): string[] => {
    const phonesThat = (kept: boolean) => phones.filter((p) => p.kept === kept).map((p) => p.name);
    const lost = phonesThat(false);
    const kept = phonesThat(true);
    const phonePoints: string[] = [];
    if (lost.length > 0) phonePoints.push(t('data.phones_lost', { names: nameList(lost) }));
    if (kept.length > 0) phonePoints.push(t('data.phones_kept', { names: nameList(kept) }));
    const points: string[] = [];
    const names = new Map(changes.map((c) => [c.integration, c.name]));
    for (const [integration, name] of names) {
      const mine = changes.filter((c) => c.integration === integration);
      const household = mine.find((c) => c.person === null);
      if (household) {
        if (integration === 'youtube') {
          points.push(
            household.enabled ? t('data.switch.youtube_on') : t('data.switch.youtube_off'),
          );
        } else if (integration === 'crunchyroll') {
          points.push(
            household.enabled ? t('data.switch.crunchyroll_on') : t('data.switch.crunchyroll_off'),
          );
        } else {
          points.push(
            household.enabled
              ? t('data.switch.other_on', { name })
              : t('data.switch.other_off', { name }),
          );
        }
      }
      const people = (enabled: boolean) =>
        mine
          .filter((c) => c.person !== null && c.enabled === enabled)
          .map((c) => c.person)
          .join(', ');
      const on = people(true);
      const off = people(false);
      if (on) points.push(t('data.switch.people_on', { name, people: on }));
      if (off) points.push(t('data.switch.people_off', { name, people: off }));
    }
    if (points.length === 0) points.push(t('data.switch.none'));
    if (!carries_switches) points.push(t('data.switch.worked_out'));
    if (skipped.length > 0) points.push(t('data.skipped', { names: skipped.join(', ') }));
    return [...phonePoints, ...points];
  };
}

/** Puts a backup back. A restore is two steps: the server
 *  reads the file and says which integration switches it will flip and what
 *  becomes of the managed phones, and only Agree applies it (internal #172). */
export function BackupRestore() {
  const { t } = useTranslation(['settings', 'common']);
  const confirm = useConfirm();
  const restorePoints = useRestorePoints();
  const serverText = useServerText();
  const [file, setFile] = useState<File | null>(null);
  const [passphrase, setPassphrase] = useState('');
  const [passphraseError, setPassphraseError] = useState<string | null>(null);
  const [adminPassword, setAdminPassword] = useState('');
  const [adminPasswordError, setAdminPasswordError] = useState<string | null>(null);
  const restore = useActionMutation({
    mutationFn: settingsApi.restore,
    // A restore can change anything, so everything refreshes: a list of
    // pages always fell behind the backup's contents (internal #463). When it
    // changed the admin login the session is gone and the next request
    // lands on the login page, with this notice still showing.
    invalidate: [EVERY_QUERY],
    onSuccess: () => {
      setFile(null);
      setPassphrase('');
      setAdminPassword('');
    },
    // A missing or wrong passphrase or admin password is shown on its
    // field; nothing changed.
    onError: (error) => {
      if (error.field === 'passphrase') {
        setPassphraseError(serverText(error));
        return true;
      }
      if (error.field === 'admin_password') {
        setAdminPasswordError(serverText(error));
        return true;
      }
      return false;
    },
  });
  const preview = useMutation<RestorePreview, ApiError, RestoreInput>({
    mutationFn: settingsApi.previewRestore,
    onSuccess: async (found, input) => {
      const ok = await confirm({
        title: t('data.restore_confirm_title'),
        body: t('data.restore_confirm'),
        points: restorePoints(found),
        confirmLabel: t('common:confirm.agree'),
      });
      if (ok) restore.mutate({ ...input, token: found.token, admin_password: adminPassword });
    },
    onError: (error) => {
      if (error.field === 'passphrase') {
        setPassphraseError(serverText(error));
      } else {
        pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
      }
    },
  });
  return (
    <AtHomeOnly>
      <Stack
        component="form"
        aria-label={t('data.restore_title')}
        spacing={1}
        onSubmit={(e) => {
          e.preventDefault();
          if (!file) return;
          setPassphraseError(null);
          setAdminPasswordError(null);
          preview.mutate({ file, passphrase });
        }}
      >
        <Hint>
          <Trans t={t} i18nKey="data.restore_hint" components={RICH} />
        </Hint>
        <FileField
          label={t('data.backup_file')}
          accept={ZIP_TYPES}
          file={file}
          onChange={setFile}
        />
        <TextField
          type="password"
          label={t('data.restore_passphrase')}
          autoComplete="off"
          value={passphrase}
          onChange={(e) => {
            setPassphrase(e.target.value);
            setPassphraseError(null);
          }}
          error={passphraseError !== null}
          helperText={passphraseError ?? t('data.restore_passphrase_hint')}
          sx={{ maxWidth: 560 }}
        />
        <TextField
          type="password"
          label={t('data.admin_password')}
          autoComplete="current-password"
          required
          value={adminPassword}
          onChange={(e) => {
            setAdminPassword(e.target.value);
            setAdminPasswordError(null);
          }}
          error={adminPasswordError !== null}
          helperText={adminPasswordError ?? t('data.restore_admin_password_hint')}
          sx={{ maxWidth: 560 }}
        />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            disabled={!file || !adminPassword}
            busy={preview.isPending || restore.isPending}
            busyLabel={preview.isPending ? t('data.restore_checking') : t('data.restoring')}
          >
            {t('data.restore')}
          </BusyButton>
        </div>
      </Stack>
    </AtHomeOnly>
  );
}
