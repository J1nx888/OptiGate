import Button from '@mui/material/Button';
import List from '@mui/material/List';
import ListItem from '@mui/material/ListItem';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import {
  deviceKeys,
  fetchGroupDomains,
  type GroupDetail,
  type GroupMember,
  groupsApi,
  useGroupQuery,
} from '@/api/endpoints/devices';
import { ActiveOverrideCard } from '@/components/ActiveOverrideCard';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { EntityPicker } from '@/components/EntityPicker';
import { GlobalSitesCard } from '@/components/GlobalSitesCard';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { PagedSitesCard } from '@/components/PagedSitesCard';
import { QueryState } from '@/components/QueryState';
import { ScheduleReachCard } from '@/components/ScheduleReachCard';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ShiftModeForm } from '@/components/ShiftModeForm';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { DEVICE_INVALIDATE, RICH } from './shared';

/** One group's page (legacy /groups/<id>). */
export function GroupDetailPage() {
  const { t } = useTranslation('devices');
  const groupId = Number(useParams().groupId);
  const query = useGroupQuery(groupId);
  return (
    <>
      <BackLink listPath="/devices" listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} listPath="/devices" listLabel={t('back_all')} />
      ) : (
        <QueryState query={query}>{(d) => <GroupCards key={d.group.id} data={d} />}</QueryState>
      )}
    </>
  );
}

function GroupCards({ data }: { data: GroupDetail }) {
  const { t } = useTranslation(['devices', 'schedules']);
  const g = data.group;
  const name = g.name;
  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          {name}
        </Typography>
        {g.ignored && <StatusChip tone="pending" label={t('groups.ignore_mode')} />}
        {g.bypass_login && !g.ignored && (
          <StatusChip tone="pending" label={t('groups.skips_login')} />
        )}
      </Stack>
      <SkipLoginCard data={data} />
      <IgnoreModeCard data={data} />
      <SectionCard title={t('group.active_title')}>
        {data.active_schedules.length ? (
          <List dense disablePadding>
            {data.active_schedules.map((s) => (
              <ListItem key={s.id} disableGutters>
                <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                  <strong>{s.name}</strong>
                  {s.lockout_all ? (
                    <StatusChip tone="blocked" label={t('schedules:full_lockout')} />
                  ) : (
                    <StatusChip tone="neutral" label={t('schedules:category_block')} />
                  )}
                </Stack>
              </ListItem>
            ))}
          </List>
        ) : (
          <Hint>{t('group.active_none', { name })}</Hint>
        )}
        <Hint>
          <Trans
            t={t}
            i18nKey="group.active_hint"
            values={{ name }}
            components={{ a: <AppLink to="/schedules" /> }}
          />
        </Hint>
      </SectionCard>
      <ScheduleReachCard
        target="group"
        name={name}
        from={`group:${String(g.id)}`}
        blocking={data}
        tableId="groupSchedulesTable"
        ignored={g.ignored}
      />
      {data.active_override ? (
        <ActiveOverrideCard
          override={data.active_override}
          name={name}
          invalidate={DEVICE_INVALIDATE}
        />
      ) : (
        // Always shown: with no schedule to shift to, it says why and
        // where to add one (it used to vanish, which read as a bug).
        <SectionCard title={t('group.shift_title')}>
          {data.override_schedules.length > 0 ? (
            <>
              <Hint>{t('group.shift_hint', { name })}</Hint>
              <ShiftModeForm
                target={`group:${String(g.id)}`}
                schedules={data.override_schedules}
                invalidate={DEVICE_INVALIDATE}
              />
            </>
          ) : (
            <Hint>
              <Trans
                t={t}
                i18nKey="group.shift_none"
                values={{ name }}
                components={{ a: <AppLink to="/schedules" /> }}
              />
            </Hint>
          )}
        </SectionCard>
      )}
      <GroupPauseCard data={data} />
      <MembersCard data={data} />
      <PagedSitesCard
        tableId="groupSitesTable"
        title={(count) => t('group.sites_title', { count })}
        ariaLabel={t('group.sites_aria')}
        emptyText={t('group.sites_empty')}
        hint={
          <Trans
            t={t}
            i18nKey="group.sites_hint"
            components={{ a: <AppLink to={`/domains?target=group:${String(g.id)}`} /> }}
          />
        }
        queryKey={(page, perPage) => deviceKeys.groupDomains(g.id, page, perPage)}
        fetchPage={(page, perPage) => fetchGroupDomains(g.id, page, perPage)}
      />
      <GlobalSitesCard domains={data.global_domains} />
    </>
  );
}

function SkipLoginCard({ data }: { data: GroupDetail }) {
  const { t } = useTranslation('devices');
  const g = data.group;
  const toggle = useActionMutation({
    mutationFn: groupsApi.setBypassLogin,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <SectionCard title={t('group.skip_title')}>
      <Hint>
        <Trans t={t} i18nKey="group.skip_hint" values={{ name: g.name }} components={RICH} />
      </Hint>
      {g.ignored && <Hint>{t('group.skip_ignored_note')}</Hint>}
      <div>
        <Button
          variant="outlined"
          disabled={toggle.isPending}
          onClick={() => {
            toggle.mutate({ id: g.id, enabled: !g.bypass_login });
          }}
        >
          {g.bypass_login ? t('group.skip_off') : t('group.skip_on')}
        </Button>
      </div>
    </SectionCard>
  );
}

function IgnoreModeCard({ data }: { data: GroupDetail }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const g = data.group;
  const toggle = useActionMutation({
    mutationFn: groupsApi.setIgnored,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <SectionCard title={t('group.ignore_title')}>
      <Hint>
        <Trans t={t} i18nKey="group.ignore_hint" values={{ name: g.name }} components={RICH} />
      </Hint>
      <div>
        {g.ignored ? (
          <Button
            variant="outlined"
            disabled={toggle.isPending}
            onClick={() => {
              toggle.mutate({ id: g.id, enabled: false });
            }}
          >
            {t('group.ignore_off')}
          </Button>
        ) : (
          <Button
            variant="contained"
            color="error"
            disabled={toggle.isPending}
            onClick={async () => {
              const ok = await confirm({
                body: t('group.ignore_confirm', { name: g.name }),
                confirmLabel: t('group.ignore_on'),
              });
              if (ok) toggle.mutate({ id: g.id, enabled: true });
            }}
          >
            {t('group.ignore_on')}
          </Button>
        )}
      </div>
    </SectionCard>
  );
}

function GroupPauseCard({ data }: { data: GroupDetail }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const g = data.group;
  const pause = useActionMutation({ mutationFn: groupsApi.pause, invalidate: DEVICE_INVALIDATE });
  const resume = useActionMutation({ mutationFn: groupsApi.resume, invalidate: DEVICE_INVALIDATE });
  const devicesLink = { a: <AppLink to="/devices" /> };
  return (
    <SectionCard title={t('group.pause_title')}>
      {g.ignored ? (
        <Hint>{t('group.pause_ignored', { name: g.name })}</Hint>
      ) : data.pause.device_count > 0 ? (
        <>
          <Hint>
            <Trans
              t={t}
              i18nKey="group.pause_hint"
              count={data.pause.device_count}
              values={{ name: g.name, paused: data.pause.paused_count }}
              components={devicesLink}
            />
          </Hint>
          <Stack direction="row" spacing={1}>
            <Button
              variant="contained"
              color="error"
              disabled={pause.isPending}
              onClick={async () => {
                const ok = await confirm({
                  body: t('group.pause_confirm', { name: g.name }),
                  confirmLabel: t('group.pause', { name: g.name }),
                });
                if (ok) pause.mutate(g.id);
              }}
            >
              {t('group.pause', { name: g.name })}
            </Button>
            <Button
              disabled={resume.isPending}
              onClick={() => {
                resume.mutate(g.id);
              }}
            >
              {t('group.resume')}
            </Button>
          </Stack>
        </>
      ) : (
        <Hint>
          <Trans
            t={t}
            i18nKey="group.pause_empty"
            values={{ name: g.name }}
            components={devicesLink}
          />
        </Hint>
      )}
    </SectionCard>
  );
}

function MembersCard({ data }: { data: GroupDetail }) {
  const { t } = useTranslation(['devices', 'common']);
  const confirm = useConfirm();
  const g = data.group;
  const [picked, setPicked] = useState<number[]>([]);
  const remove = useActionMutation({
    mutationFn: groupsApi.removeDevice,
    invalidate: DEVICE_INVALIDATE,
  });
  const add = useActionMutation({
    mutationFn: groupsApi.addDevices,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => {
      setPicked([]);
    },
  });
  const columns: Column<GroupMember>[] = [
    {
      id: 'mac',
      header: t('columns.mac'),
      cell: (m) => (
        <AppLink to={`/devices/${String(m.id)}?from=group:${String(g.id)}`}>
          <code>{m.mac_address}</code>
        </AppLink>
      ),
      sortKind: 'text',
      sortValue: (m) => m.mac_address,
    },
    {
      id: 'label',
      header: t('columns.label'),
      cell: (m) => m.label ?? '',
      sortKind: 'text',
      sortValue: (m) => m.label,
    },
    {
      id: 'status',
      header: t('columns.status'),
      cell: (m) =>
        m.ignored ? (
          <StatusChip tone="pending" label={t('status.ignored')} />
        ) : m.paused_at ? (
          <StatusChip tone="blocked" label={t('status.paused')} />
        ) : (
          <StatusChip tone="neutral" label={t('status.active')} />
        ),
      sortKind: 'text',
      sortValue: (m) => (m.ignored ? 0 : m.paused_at ? 1 : 2),
    },
    {
      id: 'actions',
      header: '',
      cell: (m) => (
        <Button
          size="small"
          color="error"
          onClick={async () => {
            // The login warning only applies when the group is what lets
            // this device skip the login.
            const values = { device: m.label ?? m.mac_address, group: g.name };
            const ok = await confirm({
              body:
                g.bypass_login && !m.bypass_login
                  ? t('group.remove_confirm_login', values)
                  : t('group.remove_confirm', values),
              confirmLabel: t('group.remove'),
            });
            if (ok) remove.mutate({ id: g.id, device_id: m.id });
          }}
        >
          {t('group.remove')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('group.members_title', { count: data.members.length })}>
      <DataTable
        tableId="groupDevicesTable"
        ariaLabel={t('group.members_aria')}
        columns={columns}
        rows={data.members}
        getRowId={(m) => m.id}
        emptyText={t('group.members_empty')}
      />
      <Hint>{t('group.add_hint', { name: g.name })}</Hint>
      <Stack
        component="form"
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('group.add', { name: g.name })}
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate({ id: g.id, device_ids: picked });
        }}
      >
        <div style={{ minWidth: 280, flex: 1 }}>
          <EntityPicker<number>
            multiple
            label={t('group.add_label')}
            placeholder={t('group.add_placeholder')}
            emptyText={t('group.add_empty')}
            options={data.addable_devices}
            value={picked}
            onChange={setPicked}
          />
        </div>
        <div>
          <Button type="submit" variant="contained" disabled={add.isPending}>
            {t('group.add', { name: g.name })}
          </Button>
        </div>
      </Stack>
    </SectionCard>
  );
}
