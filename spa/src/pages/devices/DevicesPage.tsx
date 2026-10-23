import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import {
  type AssignmentOption,
  type DeviceRow,
  devicesApi,
  type DevicesResponse,
  type GroupRow,
  groupsApi,
  type PendingDevice,
  type SpoofRow,
  useDevicesQuery,
} from '@/api/endpoints/devices';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { BulkToolbar } from '@/components/BulkToolbar';
import { type Column, DataTable } from '@/components/DataTable';
import { DownloadButton } from '@/components/DownloadButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { PaginationBar } from '@/components/PaginationBar';
import { QueryState } from '@/components/QueryState';
import { SearchBox } from '@/components/SearchBox';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { type ListParams, useListParams } from '@/hooks/useListParams';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { AssignmentPicker } from './AssignmentPicker';
import { DEVICE_INVALIDATE, RICH } from './shared';
import { deviceStatus } from './status';

/** Who gets filtered at all (legacy /devices, the internal planning notes). */
export function DevicesPage() {
  const params = useListParams();
  const list = useDevicesQuery({ q: params.q, page: params.page, per_page: params.perPage });
  return (
    <QueryState query={list}>
      {(data) => (
        <>
          {data.spoof_quarantine.length > 0 && <SpoofCard rows={data.spoof_quarantine} />}
          {data.pending.length > 0 && <PendingCard rows={data.pending} />}
          <GroupsCard groups={data.groups} />
          <PauseAllCard pausedAt={data.household_paused_at} />
          <DeviceListCard
            key={`${params.q}|${String(params.page)}|${String(params.perPage)}`}
            data={data}
            query={list}
            params={params}
          />
          <AddDeviceCard options={data.assignment_options} />
        </>
      )}
    </QueryState>
  );
}

function SpoofCard({ rows }: { rows: SpoofRow[] }) {
  const { t } = useTranslation('devices');
  const clear = useActionMutation({
    mutationFn: devicesApi.clearSpoof,
    invalidate: DEVICE_INVALIDATE,
  });
  const columns: Column<SpoofRow>[] = [
    {
      id: 'ip',
      header: t('spoof.columns.ip'),
      cell: (q) => <code>{q.ipv4_address}</code>,
      sortKind: 'ip',
      sortValue: (q) => q.ipv4_address,
    },
    {
      id: 'mac',
      header: t('spoof.columns.mac'),
      cell: (q) => (
        <>
          <code>{q.mac_address}</code>
          {q.label && ` (${q.label})`}
        </>
      ),
      sortKind: 'text',
      sortValue: (q) => q.mac_address,
    },
    {
      id: 'detected',
      header: t('spoof.columns.detected'),
      cell: (q) => <Timestamp value={q.detected_at} />,
      sortKind: 'date',
      sortValue: (q) => q.detected_at,
    },
    {
      id: 'last_seen',
      header: t('spoof.columns.last_seen'),
      cell: (q) => <Timestamp value={q.last_seen_at} />,
      sortKind: 'date',
      sortValue: (q) => q.last_seen_at,
    },
    {
      id: 'actions',
      header: '',
      cell: (q) => (
        <Button
          size="small"
          disabled={clear.isPending}
          onClick={() => {
            clear.mutate(q.ipv4_address);
          }}
        >
          {t('spoof.clear')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('spoof.title', { count: rows.length })}>
      <Alert severity="error">{t('spoof.alert')}</Alert>
      <Hint>{t('spoof.hint')}</Hint>
      <DataTable
        tableId="spoofQuarantine"
        ariaLabel={t('spoof.aria')}
        columns={columns}
        rows={rows}
        getRowId={(q) => q.ipv4_address}
        emptyText=""
      />
    </SectionCard>
  );
}

/** Shared row actions: Bypass, Ignore (confirm), Dismiss (pending card). */
function useRowActions() {
  const confirm = useConfirm();
  const { t } = useTranslation('devices');
  const bypass = useActionMutation({
    mutationFn: devicesApi.bypassLogin,
    invalidate: DEVICE_INVALIDATE,
  });
  const ignore = useActionMutation({
    mutationFn: devicesApi.bulkIgnore,
    invalidate: DEVICE_INVALIDATE,
  });
  const dismiss = useActionMutation({
    mutationFn: devicesApi.dismissPending,
    invalidate: DEVICE_INVALIDATE,
  });
  const pause = useActionMutation({ mutationFn: devicesApi.pause, invalidate: DEVICE_INVALIDATE });
  const resume = useActionMutation({
    mutationFn: devicesApi.resume,
    invalidate: DEVICE_INVALIDATE,
  });
  const remove = useActionMutation({
    mutationFn: devicesApi.remove,
    invalidate: DEVICE_INVALIDATE,
  });
  return {
    bypass: (id: number) => {
      bypass.mutate(id);
    },
    ignore: async (id: number, body: string) => {
      const ok = await confirm({ body, confirmLabel: t('actions.ignore') });
      if (ok) ignore.mutate({ ids: [id], ignored: true });
    },
    unignore: (id: number) => {
      ignore.mutate({ ids: [id], ignored: false });
    },
    dismiss: (id: number) => {
      dismiss.mutate(id);
    },
    pause: (id: number) => {
      pause.mutate(id);
    },
    resume: (id: number) => {
      resume.mutate(id);
    },
    remove: async (id: number, deleteLabel: string) => {
      const ok = await confirm({ body: t('actions.confirm_delete'), confirmLabel: deleteLabel });
      if (ok) remove.mutate(id);
    },
  };
}

function PendingCard({ rows }: { rows: PendingDevice[] }) {
  const { t } = useTranslation(['devices', 'common']);
  const zone = useHouseholdZone();
  const act = useRowActions();
  const dash = t('none');
  const columns: Column<PendingDevice>[] = [
    {
      id: 'mac',
      header: t('columns.mac'),
      cell: (d) => <code>{d.mac_address}</code>,
      sortKind: 'text',
      sortValue: (d) => d.mac_address,
    },
    {
      id: 'manufacturer',
      header: t('columns.manufacturer'),
      cell: (d) => d.manufacturer ?? dash,
      sortKind: 'text',
      sortValue: (d) => d.manufacturer,
    },
    {
      id: 'hostname',
      header: t('columns.hostname'),
      cell: (d) => d.current_hostname ?? dash,
      sortKind: 'text',
      sortValue: (d) => d.current_hostname,
    },
    {
      id: 'ip',
      header: t('columns.ip'),
      cell: (d) => d.current_ip ?? dash,
      sortKind: 'ip',
      sortValue: (d) => d.current_ip,
    },
    {
      id: 'first_seen',
      header: t('columns.first_seen'),
      cell: (d) => <Timestamp value={d.created_at} empty={dash} />,
      sortKind: 'date',
      sortValue: (d) => d.created_at,
    },
    {
      id: 'last_seen',
      header: t('columns.last_seen'),
      cell: (d) => <Timestamp value={d.network_last_seen} empty={dash} />,
      sortKind: 'date',
      sortValue: (d) => d.network_last_seen,
    },
    {
      id: 'seen_via',
      header: t('columns.seen_via'),
      cell: (d) => d.binding_source ?? dash,
      sortKind: 'text',
      sortValue: (d) => d.binding_source,
    },
    {
      id: 'attempts',
      header: t('columns.attempts'),
      cell: (d) =>
        d.login_attempts ? (
          <StatusChip
            tone="blocked"
            label={t('pending.attempts', { count: d.login_attempts.count })}
            title={t('pending.attempts_title', {
              at: d.login_attempts.last_attempt
                ? formatTimestamp(d.login_attempts.last_attempt, zone)
                : dash,
            })}
          />
        ) : (
          <Hint component="span">{t('pending.attempts_none')}</Hint>
        ),
      sortKind: 'num',
      sortValue: (d) => d.login_attempts?.count ?? 0,
    },
    {
      id: 'actions',
      header: '',
      cell: (d) => (
        <Stack direction="row" spacing={0.5} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Button size="small" component={RouterLink} to={`/devices/${String(d.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <Button
            size="small"
            title={t('actions.bypass_title')}
            onClick={() => {
              act.bypass(d.id);
            }}
          >
            {t('actions.bypass')}
          </Button>
          <Button
            size="small"
            title={t('actions.ignore_title')}
            onClick={() => void act.ignore(d.id, t('actions.confirm_ignore_pending'))}
          >
            {t('actions.ignore')}
          </Button>
          <Button
            size="small"
            title={t('actions.dismiss_title')}
            onClick={() => {
              act.dismiss(d.id);
            }}
          >
            {t('actions.dismiss')}
          </Button>
        </Stack>
      ),
    },
  ];
  return (
    <SectionCard title={t('pending.title', { count: rows.length })} highlight>
      <Hint>
        <Trans t={t} i18nKey="pending.hint" components={RICH} />
      </Hint>
      <DataTable
        tableId="pendingDevicesTable"
        ariaLabel={t('pending.aria')}
        columns={columns}
        rows={rows}
        getRowId={(d) => d.id}
        emptyText=""
      />
      <Hint>{t('pending.footer')}</Hint>
    </SectionCard>
  );
}

function GroupsCard({ groups }: { groups: GroupRow[] }) {
  const { t } = useTranslation(['devices', 'common']);
  const confirm = useConfirm();
  const [filter, setFilter] = useState('');
  const remove = useActionMutation({ mutationFn: groupsApi.remove, invalidate: DEVICE_INVALIDATE });
  const form = useForm<{ name: string }>({ defaultValues: { name: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['name']);
  const add = useActionMutation({
    mutationFn: groupsApi.create,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => {
      form.reset({ name: '' });
    },
    onError: fieldErrors,
  });
  const columns: Column<GroupRow>[] = [
    {
      id: 'name',
      header: t('groups.name'),
      cell: (g) => (
        <Stack
          direction="row"
          spacing={1}
          useFlexGap
          sx={{ alignItems: 'center', flexWrap: 'wrap' }}
        >
          <span>{g.name}</span>
          {g.ignored && (
            <StatusChip
              tone="pending"
              label={t('groups.ignore_mode')}
              title={t('groups.ignore_mode_title')}
            />
          )}
          {g.bypass_login && !g.ignored && (
            <StatusChip
              tone="pending"
              label={t('groups.skips_login')}
              title={t('groups.skips_login_title')}
            />
          )}
        </Stack>
      ),
      sortKind: 'text',
      sortValue: (g) => g.name,
      filterValue: (g) => g.name,
    },
    {
      id: 'actions',
      header: '',
      cell: (g) => (
        <Stack direction="row" spacing={0.5} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Button size="small" component={RouterLink} to={`/groups/${String(g.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <Button size="small" component={RouterLink} to={`/domains?target=group:${String(g.id)}`}>
            {t('groups.manage_domains')}
          </Button>
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('groups.confirm_delete'),
                confirmLabel: t('common:actions.delete'),
              });
              if (ok) remove.mutate(g.id);
            }}
          >
            {t('common:actions.delete')}
          </Button>
        </Stack>
      ),
    },
  ];
  return (
    <SectionCard id="groups" title={t('groups.title', { count: groups.length })}>
      <Hint>{t('groups.hint')}</Hint>
      {groups.length > 0 && (
        <TextField
          type="search"
          size="small"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
          }}
          placeholder={t('groups.filter')}
          slotProps={{ htmlInput: { 'aria-label': t('groups.filter') } }}
          sx={{ maxWidth: 280 }}
        />
      )}
      <DataTable
        tableId="groupsTable"
        ariaLabel={t('groups.aria')}
        columns={columns}
        rows={groups}
        getRowId={(g) => g.id}
        filterText={filter}
        emptyText={t('groups.empty')}
      />
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('groups.add')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            add.mutate(v.name);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="name"
          size="small"
          label={t('groups.add_label')}
          placeholder={t('groups.add_placeholder')}
          rules={{ required: t('required') }}
        />
        <Button type="submit" variant="contained" disabled={add.isPending}>
          {t('groups.add')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

function PauseAllCard({ pausedAt }: { pausedAt: string | null }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const pauseAll = useActionMutation({
    mutationFn: devicesApi.pauseAll,
    invalidate: DEVICE_INVALIDATE,
  });
  const resumeAll = useActionMutation({
    mutationFn: devicesApi.resumeAll,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <SectionCard title={t('pause_all.title')}>
      <Hint>
        <Trans
          t={t}
          i18nKey="pause_all.hint"
          components={{ ...RICH, a: <AppLink to="/schedules" /> }}
        />
      </Hint>
      {pausedAt && (
        <Hint>
          <Trans
            t={t}
            i18nKey="pause_all.paused_since"
            components={{ ...RICH, time: <Timestamp value={pausedAt} /> }}
          />
        </Hint>
      )}
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button
          variant="contained"
          color="error"
          disabled={pauseAll.isPending}
          onClick={async () => {
            const ok = await confirm({
              body: t('pause_all.confirm'),
              confirmLabel: t('pause_all.pause'),
            });
            if (ok) pauseAll.mutate();
          }}
        >
          {t('pause_all.pause')}
        </Button>
        <Button
          disabled={resumeAll.isPending}
          onClick={() => {
            resumeAll.mutate();
          }}
        >
          {t('pause_all.resume')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

function AssignedCell({ d }: { d: DeviceRow }) {
  const { t } = useTranslation('devices');
  if (d.effective_ignored) {
    return (
      <StatusChip
        tone="pending"
        label={t('status.ignored')}
        title={d.group_ignored && !d.ignored ? t('status.ignored_group_title') : undefined}
      />
    );
  }
  if (d.assignment.kind === 'user') return <>{d.assignment.label}</>;
  if (d.assignment.kind === 'group') {
    return <StatusChip tone="neutral" label={d.assignment.label ?? ''} />;
  }
  return <em>{t('assignment.none')}</em>;
}

function StatusCell({ d }: { d: DeviceRow }) {
  const { t } = useTranslation('devices');
  const zone = useHouseholdZone();
  switch (deviceStatus(d)) {
    case 'paused':
      return (
        <StatusChip
          tone="blocked"
          label={t('status.paused')}
          title={t('status.paused_title', {
            since: d.paused_at ? formatTimestamp(d.paused_at, zone) : '',
          })}
        />
      );
    case 'pending':
      return (
        <StatusChip tone="pending" label={t('status.pending')} title={t('status.pending_title')} />
      );
    case 'none':
      return <>{t('none')}</>;
    default:
      return <StatusChip tone="allowed" label={t('status.authenticated')} />;
  }
}

function DeviceListCard({
  data,
  query,
  params,
}: {
  data: DevicesResponse;
  query: UseQueryResult<DevicesResponse>;
  params: ListParams;
}) {
  const { t } = useTranslation(['devices', 'common']);
  const confirm = useConfirm();
  const act = useRowActions();
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const [panelOpen, setPanelOpen] = useState(false);
  const [groupId, setGroupId] = useState<number | ''>('');
  const ids = [...selected].map(Number);
  const clear = () => {
    setSelected(new Set());
  };
  const bulkOptions = { invalidate: DEVICE_INVALIDATE, onSuccess: clear };
  const enable = useActionMutation({ mutationFn: devicesApi.bulkResume, ...bulkOptions });
  const disable = useActionMutation({ mutationFn: devicesApi.bulkPause, ...bulkOptions });
  const bulkDelete = useActionMutation({ mutationFn: devicesApi.bulkDelete, ...bulkOptions });
  const bulkIgnore = useActionMutation({
    mutationFn: devicesApi.bulkIgnore,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: clear,
  });
  const assign = useActionMutation({
    mutationFn: devicesApi.bulkAssignGroup,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: clear,
  });
  const none = !ids.length;
  const showPanel = panelOpen && !none;
  const dash = t('none');

  const columns: Column<DeviceRow>[] = [
    {
      id: 'mac',
      header: t('columns.mac'),
      cell: (d) => <code>{d.mac_address}</code>,
      sortKind: 'text',
      sortValue: (d) => d.mac_address,
    },
    {
      id: 'manufacturer',
      header: t('columns.manufacturer'),
      cell: (d) => d.manufacturer ?? dash,
      sortKind: 'text',
      sortValue: (d) => d.manufacturer,
    },
    {
      id: 'hostname',
      header: t('columns.hostname'),
      cell: (d) => d.current_hostname ?? dash,
      sortKind: 'text',
      sortValue: (d) => d.current_hostname,
    },
    {
      id: 'ip',
      header: t('columns.ip'),
      cell: (d) => d.current_ip ?? dash,
      sortKind: 'ip',
      sortValue: (d) => d.current_ip,
    },
    {
      id: 'label',
      header: t('columns.label'),
      cell: (d) => d.label ?? '',
      sortKind: 'text',
      sortValue: (d) => d.label,
    },
    {
      id: 'assigned',
      header: t('columns.assigned'),
      cell: (d) => <AssignedCell d={d} />,
      sortKind: 'text',
      sortValue: (d) => (d.effective_ignored ? '' : (d.assignment.label ?? '')),
    },
    {
      id: 'status',
      header: t('columns.status'),
      cell: (d) => <StatusCell d={d} />,
      sortKind: 'text',
      sortValue: (d) => deviceStatus(d),
    },
    {
      id: 'bump',
      header: t('columns.bump'),
      cell: (d) => (
        <StatusChip
          tone={d.bump_enabled ? 'allowed' : 'neutral'}
          label={d.bump_enabled ? t('yes') : t('no')}
        />
      ),
      sortKind: 'text',
      sortValue: (d) => (d.bump_enabled ? 0 : 1),
    },
    {
      id: 'bypass',
      header: t('columns.bypass'),
      cell: (d) =>
        d.bypass_login ? (
          <StatusChip tone="pending" label={t('yes')} />
        ) : d.group_bypass_login ? (
          <StatusChip tone="pending" label={t('group_bypass')} title={t('group_bypass_title')} />
        ) : (
          dash
        ),
      sortKind: 'text',
      sortValue: (d) => (d.bypass_login ? 0 : d.group_bypass_login ? 1 : 2),
    },
    {
      id: 'last_seen',
      header: t('columns.last_seen'),
      cell: (d) => <Timestamp value={d.network_last_seen} empty={t('list.never')} />,
      sortKind: 'date',
      sortValue: (d) => d.network_last_seen,
    },
    {
      id: 'actions',
      header: '',
      cell: (d) => (
        <Stack direction="row" spacing={0.5} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Button size="small" component={RouterLink} to={`/devices/${String(d.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <Button size="small" component={RouterLink} to={`/domains?target=device:${String(d.id)}`}>
            {t('actions.domains')}
          </Button>
          {d.pending && (
            <Button
              size="small"
              title={t('actions.bypass_title')}
              onClick={() => {
                act.bypass(d.id);
              }}
            >
              {t('actions.bypass')}
            </Button>
          )}
          {d.ignored ? (
            <Button
              size="small"
              title={t('actions.unignore_title')}
              onClick={() => {
                act.unignore(d.id);
              }}
            >
              {t('actions.unignore')}
            </Button>
          ) : !d.group_ignored ? (
            <Button
              size="small"
              title={t('actions.ignore_title')}
              onClick={() => void act.ignore(d.id, t('actions.confirm_ignore'))}
            >
              {t('actions.ignore')}
            </Button>
          ) : null}
          {!d.effective_ignored &&
            (d.paused_at ? (
              <Button
                size="small"
                onClick={() => {
                  act.resume(d.id);
                }}
              >
                {t('actions.resume')}
              </Button>
            ) : (
              <Button
                size="small"
                color="error"
                onClick={() => {
                  act.pause(d.id);
                }}
              >
                {t('actions.pause')}
              </Button>
            ))}
          <Button
            size="small"
            color="error"
            onClick={() => void act.remove(d.id, t('common:actions.delete'))}
          >
            {t('common:actions.delete')}
          </Button>
        </Stack>
      ),
    },
  ];

  return (
    <SectionCard title={t('list.title', { count: data.page.total })}>
      <Hint>
        <Trans t={t} i18nKey="list.hint" components={RICH} />
      </Hint>
      {data.items.length > 0 && (
        <>
          <BulkToolbar
            leading={<DownloadButton href="/devices/export.csv" label={t('list.download')} />}
            countText={none ? t('list.selection_hint') : t('list.selected', { count: ids.length })}
          >
            <Button
              size="small"
              disabled={none || enable.isPending}
              onClick={() => {
                enable.mutate(ids);
              }}
            >
              {t('list.enable')}
            </Button>
            <Button
              size="small"
              disabled={none || disable.isPending}
              onClick={() => {
                disable.mutate(ids);
              }}
            >
              {t('list.disable')}
            </Button>
            <Button
              size="small"
              color="error"
              disabled={none || bulkDelete.isPending}
              onClick={async () => {
                const ok = await confirm({
                  body: t('list.confirm_bulk_delete'),
                  confirmLabel: t('common:actions.delete'),
                });
                if (ok) bulkDelete.mutate(ids);
              }}
            >
              {t('common:actions.delete')}
            </Button>
            <Button
              size="small"
              title={t('list.ignore_title')}
              disabled={none || bulkIgnore.isPending}
              onClick={async () => {
                const ok = await confirm({
                  body: t('list.confirm_bulk_ignore'),
                  confirmLabel: t('actions.ignore'),
                });
                if (ok) bulkIgnore.mutate({ ids, ignored: true });
              }}
            >
              {t('actions.ignore')}
            </Button>
            <Button
              size="small"
              title={t('list.unignore_title')}
              disabled={none || bulkIgnore.isPending}
              onClick={() => {
                bulkIgnore.mutate({ ids, ignored: false });
              }}
            >
              {t('actions.unignore')}
            </Button>
            <Button
              size="small"
              disabled={none}
              aria-expanded={showPanel}
              onClick={() => {
                setPanelOpen(!showPanel);
              }}
            >
              {t('list.manage')}
            </Button>
          </BulkToolbar>
          <Collapse in={showPanel} unmountOnExit>
            <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} sx={{ mb: 1 }}>
              <TextField
                select
                size="small"
                label={t('list.group_label')}
                value={groupId}
                disabled={!data.groups.length}
                onChange={(e) => {
                  setGroupId(Number(e.target.value));
                }}
                sx={{ minWidth: 240 }}
              >
                {data.groups.map((g) => (
                  <MenuItem key={g.id} value={g.id}>
                    {g.name}
                  </MenuItem>
                ))}
              </TextField>
              <Button
                variant="contained"
                size="small"
                disabled={groupId === '' || assign.isPending}
                onClick={() => {
                  if (groupId !== '') assign.mutate({ ids, group_id: groupId });
                }}
              >
                {t('list.apply')}
              </Button>
            </Stack>
            {!data.groups.length && <Hint>{t('list.no_groups')}</Hint>}
          </Collapse>
        </>
      )}
      {data.any_devices_exist && (
        <>
          <SearchBox
            initial={params.q}
            placeholder={t('list.search')}
            onSearch={(q) => {
              params.update({ q });
            }}
          />
          {params.q && <Hint>{t('list.search_hint', { q: params.q })}</Hint>}
          {data.page.total > Math.min(...data.page.per_page_options) && (
            <PaginationBar info={data.page} params={params} />
          )}
        </>
      )}
      <DataTable
        tableId="devicesTable"
        ariaLabel={t('list.aria')}
        columns={columns}
        rows={data.items}
        getRowId={(d) => d.id}
        selectable
        selected={selected}
        onSelectedChange={setSelected}
        emptyText={params.q ? t('list.no_match', { q: params.q }) : t('list.empty')}
      />
      {data.page.total_pages > 1 && <PaginationBar info={data.page} params={params} />}
      {query.isFetching && <Hint>{t('common:status.loading')}</Hint>}
    </SectionCard>
  );
}

interface NewDevice {
  mac_address: string;
  label: string;
  assignment: string;
}

function AddDeviceCard({ options }: { options: AssignmentOption[] }) {
  const { t } = useTranslation('devices');
  const defaults: NewDevice = { mac_address: '', label: '', assignment: '' };
  const form = useForm<NewDevice>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['mac_address']);
  const add = useActionMutation({
    mutationFn: devicesApi.create,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('add.title')}>
      <Stack
        component="form"
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        noValidate
        aria-label={t('add.title')}
        sx={{ flexWrap: 'wrap', alignItems: { md: 'flex-start' } }}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            add.mutate(v);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="mac_address"
          size="small"
          label={t('add.mac')}
          placeholder={t('add.mac_placeholder')}
          rules={{ required: t('required') }}
        />
        <RhfTextField
          control={form.control}
          name="label"
          size="small"
          label={t('add.label')}
          placeholder={t('add.label_placeholder')}
        />
        <Controller
          control={form.control}
          name="assignment"
          render={({ field }) => (
            <AssignmentPicker options={options} value={field.value} onChange={field.onChange} />
          )}
        />
        <Button type="submit" variant="contained" disabled={add.isPending}>
          {t('add.submit')}
        </Button>
      </Stack>
    </SectionCard>
  );
}
