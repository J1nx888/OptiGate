import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink, useNavigate, useParams } from 'react-router';

import {
  type AllowlistEntryDetail,
  type AllowlistGroupDetail,
  type AllowlistMember,
  allowlistApi,
  useAllowlistEntryQuery,
  useAllowlistGroupQuery,
} from '@/api/endpoints/allowlist';
import { ApiError } from '@/api/errors';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { DeleteRule } from '@/pages/rules/DeleteRule';
import { rulesPath } from '@/pages/rules/sections';

import { RegexCheckbox } from './RegexCheckbox';
import { NotFoundNotice } from './DomainDetailPage';
import { DOMAIN_INVALIDATE } from './shared';

/** Give it a `key` of the access: it starts again when that changes, since
 *  a page's first answer can be an old one. */
function AccessForm({
  access,
  onSave,
  pending,
  hint,
  title,
}: {
  access: AccessSelection;
  onSave: (access: AccessSelection) => void;
  pending: boolean;
  hint: string;
  title: string;
}) {
  const { t } = useTranslation('domains');
  const form = useForm<{ access: AccessSelection }>({ defaultValues: { access } });
  return (
    <>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={title}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            onSave(v.access);
          })(e)
        }
      >
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="allow" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={pending}>
            {t('detail.save')}
          </Button>
        </div>
      </Stack>
      <Hint>{hint}</Hint>
    </>
  );
}

/** One Global Always Allow entry (legacy /adguard-allowlist/<id>). */
export function AllowlistEntryPage() {
  const { t } = useTranslation('domains');
  const entryId = Number(useParams().allowlistId);
  const query = useAllowlistEntryQuery(entryId);
  const notFound = query.isError && ApiError.from(query.error).status === 404;
  return (
    <>
      <BackLink listPath={rulesPath('sites')} listLabel={t('back_all')} />
      {notFound ? (
        <NotFoundNotice query={query} />
      ) : (
        <QueryState query={query}>{(d) => <EntryCards key={d.entry.id} data={d} />}</QueryState>
      )}
    </>
  );
}

/** The site and the note, a form of their own: saving them leaves the rest
 *  of the page as it is. */
function SiteCard({ entry }: { entry: AllowlistEntryDetail['entry'] }) {
  const { t } = useTranslation('domains');
  const form = useForm<{ pattern: string; is_regex: boolean; note: string }>({
    defaultValues: {
      pattern: entry.pattern_display,
      is_regex: entry.is_regex,
      note: entry.note ?? '',
    },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['pattern', 'note']);
  const update = useActionMutation({
    mutationFn: allowlistApi.update,
    invalidate: DOMAIN_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('allowlist_entry.pattern_title')}>
      <Stack
        component="form"
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        noValidate
        aria-label={t('allowlist_entry.pattern_title')}
        sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            update.mutate({ id: entry.id, ...v });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="pattern"
          size="small"
          label={t('add.pattern')}
          rules={{ required: t('required') }}
          sx={{ minWidth: 240 }}
        />
        <Controller
          name="is_regex"
          control={form.control}
          render={({ field }) => <RegexCheckbox checked={field.value} onChange={field.onChange} />}
        />
        <RhfTextField control={form.control} name="note" size="small" label={t('detail.note')} />
        <Button type="submit" variant="contained" disabled={update.isPending}>
          {t('detail.save')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

function EntryCards({ data }: { data: AllowlistEntryDetail }) {
  const { t } = useTranslation('domains');
  const { entry, group } = data;
  const id = entry.id;
  const join = useActionMutation({
    mutationFn: allowlistApi.putInGroup,
    invalidate: DOMAIN_INVALIDATE,
  });
  const leave = useActionMutation({
    mutationFn: allowlistApi.takeOutOfGroup,
    invalidate: DOMAIN_INVALIDATE,
  });
  const setAccess = useActionMutation({
    mutationFn: allowlistApi.setAccess,
    invalidate: DOMAIN_INVALIDATE,
  });
  const [pick, setPick] = useState<number | ''>(data.all_groups[0]?.id ?? '');
  const groupLink = group
    ? `/allowlist-groups/${String(group.id)}?from=allowlist:${String(id)}`
    : '';

  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          <PatternText display={entry.pattern_display} isRegex={entry.is_regex} />{' '}
          <Chip size="small" label={t('allowlist_entry.badge')} />
        </Typography>
        <DeleteRule
          id={id}
          name={entry.pattern_display}
          question={t('allowlist_entry.confirm_delete', { name: entry.pattern_display })}
          tab="sites"
          remove={allowlistApi.remove}
          invalidate={DOMAIN_INVALIDATE}
        />
      </Stack>
      <Hint sx={{ mb: 2 }}>{t('allowlist_entry.hint')}</Hint>

      <SiteCard key={JSON.stringify(entry)} entry={entry} />

      <SectionCard title={t('allowlist_entry.group_title')}>
        {group ? (
          <>
            <Typography>
              <Trans
                t={t}
                i18nKey="allowlist_entry.in_group"
                values={{ name: group.name }}
                components={{ a: <AppLink to={groupLink} /> }}
              />
            </Typography>
            <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
              <Button
                size="small"
                variant="outlined"
                disabled={leave.isPending}
                onClick={() => {
                  leave.mutate(id);
                }}
              >
                {t('allowlist_entry.take_out')}
              </Button>
              <Hint component="span">{t('allowlist_entry.take_out_hint')}</Hint>
            </Stack>
          </>
        ) : data.all_groups.length ? (
          <>
            <Stack direction="row" spacing={1}>
              <TextField
                select
                size="small"
                label={t('allowlist_entry.pick_group')}
                value={pick}
                onChange={(e) => {
                  setPick(Number(e.target.value));
                }}
                sx={{ minWidth: 200 }}
              >
                {data.all_groups.map((g) => (
                  <MenuItem key={g.id} value={g.id}>
                    {g.name}
                  </MenuItem>
                ))}
              </TextField>
              <Button
                variant="contained"
                disabled={pick === '' || join.isPending}
                onClick={() => {
                  if (pick !== '') join.mutate({ id, groupId: pick });
                }}
              >
                {t('allowlist_entry.put_in')}
              </Button>
            </Stack>
            <Hint>{t('allowlist_entry.put_in_hint')}</Hint>
          </>
        ) : (
          <Hint>{t('allowlist_entry.no_groups')}</Hint>
        )}
      </SectionCard>

      <SectionCard title={t('allowlist_entry.applies_title')}>
        {group ? (
          <Hint>
            <Trans
              t={t}
              i18nKey="allowlist_entry.set_by_group"
              values={{ name: group.name }}
              components={{ a: <AppLink to={groupLink} /> }}
            />
          </Hint>
        ) : (
          <AccessForm
            key={JSON.stringify(data.access)}
            access={data.access}
            title={t('allowlist_entry.applies_title')}
            hint={t('allowlist_entry.applies_hint')}
            pending={setAccess.isPending}
            onSave={(access) => {
              setAccess.mutate({ id, access });
            }}
          />
        )}
      </SectionCard>
    </>
  );
}

/** A Global Always Allow group (legacy /allowlist-groups/<id>). */
export function AllowlistGroupPage() {
  const { t } = useTranslation('domains');
  const groupId = Number(useParams().groupId);
  const query = useAllowlistGroupQuery(groupId);
  const notFound = query.isError && ApiError.from(query.error).status === 404;
  return (
    <>
      <BackLink listPath={rulesPath('sites')} listLabel={t('back_all')} />
      {notFound ? (
        <NotFoundNotice query={query} />
      ) : (
        <QueryState query={query}>{(d) => <GroupCards key={d.group.id} data={d} />}</QueryState>
      )}
    </>
  );
}

function GroupNameCard({ group }: { group: AllowlistGroupDetail['group'] }) {
  const { t } = useTranslation('domains');
  const form = useForm<{ name: string }>({ defaultValues: { name: group.name } });
  const fieldErrors = useServerFieldErrors(form.setError, ['name']);
  const rename = useActionMutation({
    mutationFn: allowlistApi.renameGroup,
    invalidate: DOMAIN_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('allowlist_group.name_title')}>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('allowlist_group.name_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            rename.mutate({ id: group.id, name: v.name });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="name"
          size="small"
          label={t('allowlist_group.name')}
          rules={{ required: t('required') }}
          slotProps={{ htmlInput: { maxLength: 80 } }}
        />
        <Button type="submit" variant="contained" disabled={rename.isPending}>
          {t('detail.save')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

function GroupCards({ data }: { data: AllowlistGroupDetail }) {
  const { t } = useTranslation(['domains', 'common']);
  const navigate = useNavigate();
  const confirm = useConfirm();
  const { group, members } = data;
  const count = members.length;
  const setAccess = useActionMutation({
    mutationFn: allowlistApi.setGroupAccess,
    invalidate: DOMAIN_INVALIDATE,
  });
  const remove = useActionMutation({
    mutationFn: allowlistApi.removeGroup,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => navigate(rulesPath('sites')),
  });
  const columns: Column<AllowlistMember>[] = [
    {
      id: 'pattern',
      header: t('always_allow.columns.pattern'),
      cell: (m) => <PatternText display={m.pattern_display} isRegex={m.is_regex} />,
      sortKind: 'text',
      sortValue: (m) => m.pattern_display,
    },
    {
      id: 'note',
      header: t('always_allow.columns.note'),
      cell: (m) => m.note ?? '',
      sortKind: 'text',
      sortValue: (m) => m.note,
    },
    {
      id: 'edit',
      header: '',
      cell: (m) => (
        <Button
          size="small"
          component={RouterLink}
          to={`/allowlist/${String(m.id)}?from=allowlist_group:${String(group.id)}`}
        >
          {t('always_allow.edit')}
        </Button>
      ),
    },
  ];
  return (
    <>
      <Typography variant="h5" component="h1" sx={{ mb: 1 }}>
        {group.name} <Chip size="small" label={t('allowlist_group.badge')} />
      </Typography>
      <Hint sx={{ mb: 2 }}>{t('allowlist_group.hint', { count })}</Hint>

      <GroupNameCard key={group.name} group={group} />

      <SectionCard title={t('allowlist_entry.applies_title')}>
        <AccessForm
          key={JSON.stringify(data.access)}
          access={data.access}
          title={t('allowlist_entry.applies_title')}
          hint={t('allowlist_group.applies_hint')}
          pending={setAccess.isPending}
          onSave={(access) => {
            setAccess.mutate({ id: group.id, access });
          }}
        />
      </SectionCard>

      <SectionCard title={t('allowlist_group.members_title')}>
        {count > 0 && (
          <DataTable
            tableId="allowGroupMembers"
            ariaLabel={t('allowlist_group.members_aria')}
            columns={columns}
            rows={members}
            getRowId={(m) => m.id}
            emptyText=""
          />
        )}
        <Hint>{t('allowlist_group.add_more')}</Hint>
        <div>
          <Button
            color="error"
            variant="outlined"
            size="small"
            disabled={remove.isPending}
            onClick={async () => {
              const ok = await confirm({
                body: t('always_allow.confirm_remove_group', { name: group.name, count }),
                confirmLabel: t('allowlist_group.remove', { count }),
              });
              if (ok) remove.mutate(group.id);
            }}
          >
            {t('allowlist_group.remove', { count })}
          </Button>
        </div>
      </SectionCard>
    </>
  );
}
