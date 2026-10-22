import Autocomplete from '@mui/material/Autocomplete';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import {
  type AllowlistMember,
  type AllowlistOverview,
  allowlistApi,
  type NewAllowlistEntry,
  type Scope,
  useAllowlistQuery,
} from '@/api/endpoints/allowlist';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { scopeText } from '@/components/scope';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { RegexCheckbox } from './AddDomainCards';
import { DOMAIN_INVALIDATE, RICH } from './shared';

/** Global Always Allow: groups (collapsed by default, remembered per
 *  browser -- internal #33), entries in no group, and the add form. */
export function AlwaysAllowCard() {
  const { t } = useTranslation('domains');
  const query = useAllowlistQuery();
  return (
    <QueryState query={query}>
      {(data) => {
        const total = data.ungrouped.length + data.groups.reduce((n, g) => n + g.members.length, 0);
        return (
          <SectionCard title={t('always_allow.title', { count: total })}>
            <Hint>{t('always_allow.hint')}</Hint>
            <Hint>{t('always_allow.groups_hint')}</Hint>
            <div>
              {data.groups.map((g) => (
                <AllowGroup key={g.id} group={g} />
              ))}
            </div>
            {data.ungrouped.length > 0 && <Ungrouped data={data} />}
            <AddAllowForm groupNames={data.group_names} />
          </SectionCard>
        );
      }}
    </QueryState>
  );
}

function useScopeText() {
  const { t } = useTranslation(['common', 'domains']);
  return (scope: Scope) => scopeText(scope, t('access.everyone'), t('domains:scope.nobody'));
}

function useRemoveEntry() {
  const { t } = useTranslation(['domains', 'common']);
  const confirm = useConfirm();
  const remove = useActionMutation({
    mutationFn: allowlistApi.remove,
    invalidate: DOMAIN_INVALIDATE,
  });
  return (m: AllowlistMember) => (
    <Stack direction="row" spacing={1}>
      <Button size="small" component={RouterLink} to={`/allowlist/${String(m.id)}`}>
        {t('always_allow.edit')}
      </Button>
      <Button
        size="small"
        color="error"
        onClick={async () => {
          const ok = await confirm({
            body: t('always_allow.confirm_remove', { pattern: m.pattern_display }),
            confirmLabel: t('common:actions.remove'),
          });
          if (ok) remove.mutate(m.id);
        }}
      >
        {t('common:actions.remove')}
      </Button>
    </Stack>
  );
}

function AllowGroup({ group }: { group: AllowlistOverview['groups'][number] }) {
  const { t } = useTranslation('domains');
  const confirm = useConfirm();
  const scope = useScopeText();
  const actions = useRemoveEntry();
  const removeGroup = useActionMutation({
    mutationFn: allowlistApi.removeGroup,
    invalidate: DOMAIN_INVALIDATE,
  });
  const count = group.members.length;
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
    { id: 'actions', header: '', cell: actions },
  ];
  return (
    <RememberedAccordion
      id={`allowGroupBox${String(group.id)}`}
      title={
        <>
          {group.name}{' '}
          <Typography component="span" variant="body2" color="text.secondary">
            {t('always_allow.group_summary', { count, scope: scope(group.scope) })}
          </Typography>
        </>
      }
    >
      <Stack spacing={1}>
        {/* The actions sit in the panel: the summary itself is the
            accordion's button, and buttons can't nest (D14-3). */}
        <Stack direction="row" spacing={1}>
          <Button size="small" component={RouterLink} to={`/allowlist-groups/${String(group.id)}`}>
            {t('always_allow.manage_group')}
          </Button>
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('always_allow.confirm_remove_group', { name: group.name, count }),
                confirmLabel: t('always_allow.remove_group'),
              });
              if (ok) removeGroup.mutate(group.id);
            }}
          >
            {t('always_allow.remove_group')}
          </Button>
        </Stack>
        {count ? (
          <DataTable
            tableId={`allowGroup${String(group.id)}`}
            ariaLabel={group.name}
            columns={columns}
            rows={group.members}
            getRowId={(m) => m.id}
            emptyText=""
          />
        ) : (
          <Hint>{t('always_allow.group_empty')}</Hint>
        )}
      </Stack>
    </RememberedAccordion>
  );
}

function Ungrouped({ data }: { data: AllowlistOverview }) {
  const { t } = useTranslation('domains');
  const scope = useScopeText();
  const actions = useRemoveEntry();
  type Row = AllowlistOverview['ungrouped'][number];
  const columns: Column<Row>[] = [
    {
      id: 'pattern',
      header: t('always_allow.columns.pattern'),
      cell: (m) => <PatternText display={m.pattern_display} isRegex={m.is_regex} />,
      sortKind: 'text',
      sortValue: (m) => m.pattern_display,
    },
    {
      id: 'scope',
      header: t('always_allow.columns.applies_to'),
      cell: (m) => scope(m.scope),
      sortKind: 'text',
      sortValue: (m) => scope(m.scope),
    },
    {
      id: 'note',
      header: t('always_allow.columns.note'),
      cell: (m) => m.note ?? '',
      sortKind: 'text',
      sortValue: (m) => m.note,
    },
    { id: 'actions', header: '', cell: actions },
  ];
  return (
    <>
      {data.groups.length > 0 && (
        <Typography variant="subtitle1" component="h3" sx={{ fontWeight: 600 }}>
          {t('always_allow.not_in_group')}
        </Typography>
      )}
      <DataTable
        tableId="globalAllowTable"
        ariaLabel={t('always_allow.table_aria')}
        columns={columns}
        rows={data.ungrouped}
        getRowId={(m) => m.id}
        emptyText=""
      />
    </>
  );
}

const NEW_ENTRY: NewAllowlistEntry = {
  pattern: '',
  is_regex: false,
  note: '',
  group: '',
  access: EMPTY_ACCESS,
};

function AddAllowForm({ groupNames }: { groupNames: string[] }) {
  const { t } = useTranslation('domains');
  const form = useForm<NewAllowlistEntry>({ defaultValues: NEW_ENTRY });
  const fieldErrors = useServerFieldErrors(form.setError, ['pattern', 'group', 'note']);
  const create = useActionMutation({
    mutationFn: allowlistApi.create,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => {
      form.reset(NEW_ENTRY);
    },
    onError: fieldErrors,
  });
  return (
    <>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('always_allow.submit')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            create.mutate(v);
          })(e)
        }
      >
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={1}
          useFlexGap
          sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
        >
          <RhfTextField
            control={form.control}
            name="pattern"
            size="small"
            label={t('add.pattern')}
            placeholder={t('always_allow.pattern_placeholder')}
            rules={{ required: t('required') }}
            sx={{ minWidth: 240 }}
          />
          <Controller
            name="is_regex"
            control={form.control}
            render={({ field }) => (
              <RegexCheckbox checked={field.value} onChange={field.onChange} />
            )}
          />
          <Controller
            name="group"
            control={form.control}
            render={({ field }) => (
              <Autocomplete
                freeSolo
                options={groupNames}
                inputValue={field.value}
                onInputChange={(_e, value) => {
                  field.onChange(value);
                }}
                sx={{ minWidth: 240 }}
                renderInput={(params) => (
                  <TextField
                    {...params}
                    size="small"
                    label={t('always_allow.group')}
                    placeholder={t('always_allow.group_placeholder')}
                    slotProps={{
                      ...params.slotProps,
                      htmlInput: { ...params.slotProps.htmlInput, maxLength: 80 },
                    }}
                  />
                )}
              />
            )}
          />
          <RhfTextField control={form.control} name="note" size="small" label={t('add.note')} />
        </Stack>
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="allow" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {t('always_allow.submit')}
          </Button>
        </div>
      </Stack>
      <Hint>
        <Trans t={t} i18nKey="always_allow.add_hint" components={RICH} />
      </Hint>
    </>
  );
}
