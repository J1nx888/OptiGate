import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import Typography from '@mui/material/Typography';
import { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type FilterList,
  filterListKeys,
  filterListsApi,
  type NewFilterList,
  REWRITE_SCOPES,
  type RewriteScope,
  SKIP_REASONS,
  useFilterListsQuery,
} from '@/api/endpoints/filterLists';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import { StatusChip } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { RuleFold } from '@/pages/rules/RuleFold';

import { RICH } from './shared';

const INVALIDATE = [filterListKeys.all, siteCheckKeys.filtersSaved];

/** Filters tab: the household's ad and tracker lists, which the DNS server applies to every
 *  device (docs/features/filter-lists.md). Its own query: the lists aren't part of SettingsView. */
export function FilterListsCard() {
  const { t } = useTranslation('settings');
  const lists = useFilterListsQuery();
  return (
    <RuleFold
      section="filter-lists"
      title={t('filter_lists.title')}
      summary={lists.data && <FilterListsState items={lists.data.items} />}
    >
      <Stack spacing={1}>
        <Hint>{t('filter_lists.summary')}</Hint>
        <MoreDetails>
          <Hint>
            <Trans t={t} i18nKey="filter_lists.hint" components={RICH} />
          </Hint>
        </MoreDetails>
        <QueryState query={lists}>
          {(data) => (
            <>
              <FilterListTable items={data.items} />
              <RewriteScopeChoice scope={data.rewrite_scope} />
            </>
          )}
        </QueryState>
        <AddFilterListForm />
      </Stack>
    </RuleFold>
  );
}

/** How many subscribed lists are on, and how they are: how many have a
 *  problem, how many still wait for their first download, or else when the one
 *  updated longest ago was. */
function FilterListsState({ items }: { items: FilterList[] }) {
  const { t } = useTranslation('settings');
  const on = items.filter((list) => list.enabled && !list.local);
  const lists = t('filter_lists.state', { count: on.length });

  const failing = on.filter((list) => list.last_error).length;
  if (failing > 0) return <>{t('filter_lists.state_failing', { lists, count: failing })}</>;

  const times = on.map((list) => list.last_synced_at).filter((time) => time !== null);
  const waiting = on.length - times.length;
  if (waiting > 0) return <>{t('filter_lists.state_waiting', { lists, count: waiting })}</>;

  const updated = times.sort().at(0);
  if (!updated) return <>{lists}</>;
  return (
    <Trans
      t={t}
      i18nKey="filter_lists.state_updated"
      count={on.length}
      components={{ time: <Timestamp value={updated} /> }}
    />
  );
}

function FilterListTable({ items }: { items: FilterList[] }) {
  const { t } = useTranslation(['settings', 'common']);
  const confirm = useConfirm();
  const [shown, setShown] = useState<number | null>(null);
  const skipsId = useId();
  const toggle = useActionMutation({
    mutationFn: filterListsApi.setEnabled,
    invalidate: INVALIDATE,
  });
  const remove = useActionMutation({ mutationFn: filterListsApi.remove, invalidate: INVALIDATE });
  const update = useActionMutation({
    mutationFn: filterListsApi.updateNow,
    invalidate: INVALIDATE,
  });

  const columns: Column<FilterList>[] = [
    {
      id: 'name',
      header: t('filter_lists.columns.name'),
      cell: (list) => (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <span>{list.name}</span>
          {list.builtin && <StatusChip tone="neutral" label={t('filter_lists.builtin')} />}
          {list.local && <StatusChip tone="neutral" label={t('filter_lists.local')} />}
          {list.allowlist && <StatusChip tone="allowed" label={t('filter_lists.allowlist')} />}
        </Stack>
      ),
      sortKind: 'text',
      sortValue: (list) => list.name,
    },
    {
      id: 'rules',
      header: t('filter_lists.columns.rules'),
      cell: (list) => list.rule_count,
      sortKind: 'num',
      sortValue: (list) => list.rule_count,
      align: 'right',
    },
    {
      id: 'skipped',
      header: t('filter_lists.columns.skipped'),
      cell: (list) =>
        hasSkipDetails(list) ? (
          <Link
            component="button"
            type="button"
            variant="body2"
            aria-expanded={shown === list.id}
            aria-controls={shown === list.id ? skipsId : undefined}
            aria-label={t('filter_lists.skips_show', {
              name: list.name,
              number: list.skipped_count,
            })}
            onClick={() => {
              setShown(shown === list.id ? null : list.id);
            }}
          >
            {list.skipped_count}
          </Link>
        ) : (
          list.skipped_count
        ),
      sortKind: 'num',
      sortValue: (list) => list.skipped_count,
      align: 'right',
    },
    {
      id: 'updated',
      header: t('filter_lists.columns.updated'),
      cell: (list) => <Timestamp value={list.last_synced_at} empty={t('common:status.never')} />,
      sortKind: 'date',
      sortValue: (list) => list.last_synced_at,
    },
    {
      id: 'error',
      header: t('filter_lists.columns.error'),
      cell: (list) => list.last_error ?? '',
    },
    {
      id: 'enabled',
      header: t('filter_lists.columns.enabled'),
      cell: (list) => (
        <Switch
          checked={list.enabled}
          disabled={toggle.isPending}
          slotProps={{
            input: { 'aria-label': t('filter_lists.enabled_for', { name: list.name }) },
          }}
          onChange={(e) => {
            toggle.mutate({ id: list.id, enabled: e.target.checked });
          }}
        />
      ),
    },
    {
      id: 'actions',
      header: '',
      cell: (list) =>
        !list.builtin && (
          <BusyButton
            size="small"
            color="error"
            busy={remove.isPending && remove.variables === list.id}
            busyLabel={t('filter_lists.removing')}
            onClick={async () => {
              const ok = await confirm({
                body: t('filter_lists.confirm_remove', { name: list.name }),
                confirmLabel: t('common:actions.remove'),
              });
              if (ok) remove.mutate(list.id);
            }}
          >
            {t('common:actions.remove')}
          </BusyButton>
        ),
    },
  ];

  const shownList = items.find((list) => list.id === shown);

  return (
    <>
      <DataTable
        tableId="filterListsTable"
        ariaLabel={t('filter_lists.aria')}
        columns={columns}
        rows={items}
        getRowId={(list) => list.id}
        emptyText={t('filter_lists.empty')}
      />
      {shownList && <SkipDetails id={skipsId} list={shownList} />}
      <div>
        <BusyButton
          variant="contained"
          busy={update.isPending}
          busyLabel={t('filter_lists.updating')}
          onClick={() => {
            update.mutate();
          }}
        >
          {t('filter_lists.update')}
        </BusyButton>
      </div>
    </>
  );
}

/** Whether a list has skips by reason or left-out lines to show. */
function hasSkipDetails(list: FilterList) {
  return (
    list.excluded_count > 0 || SKIP_REASONS.some((reason) => (list.skipped_by[reason] ?? 0) > 0)
  );
}

/** One list's skipped lines by reason, and the lines its !#if conditions left out. */
function SkipDetails({ id, list }: { id: string; list: FilterList }) {
  const { t } = useTranslation('settings');
  const title = t('filter_lists.skips_title', { name: list.name });
  const reasons = SKIP_REASONS.filter((reason) => (list.skipped_by[reason] ?? 0) > 0);
  return (
    <div id={id}>
      <Hint>{title}</Hint>
      <Table size="small" aria-label={title} sx={{ maxWidth: 720 }}>
        <TableBody>
          {reasons.map((reason) => (
            <TableRow key={reason}>
              <TableCell>{t(`filter_lists.skip_reasons.${reason}`)}</TableCell>
              <TableCell align="right">{list.skipped_by[reason]}</TableCell>
            </TableRow>
          ))}
          {list.excluded_count > 0 && (
            <TableRow>
              <TableCell>{t('filter_lists.excluded')}</TableCell>
              <TableCell align="right">{list.excluded_count}</TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}

/** "Custom answers from": the household's own lists only, or every list. Answers that block apply from
 *  every list either way. */
function RewriteScopeChoice({ scope }: { scope: RewriteScope }) {
  const { t } = useTranslation('settings');
  const labelId = useId();
  const save = useActionMutation({
    mutationFn: filterListsApi.setRewriteScope,
    invalidate: INVALIDATE,
  });
  return (
    <Stack spacing={0.5}>
      <Typography id={labelId} variant="subtitle2">
        {t('filter_lists.rewrite_scope.label')}
      </Typography>
      <ToggleButtonGroup
        exclusive
        size="small"
        value={scope}
        aria-labelledby={labelId}
        disabled={save.isPending}
        onChange={(_e, value: RewriteScope | null) => {
          if (value && value !== scope) save.mutate(value);
        }}
      >
        {REWRITE_SCOPES.map((value) => (
          <ToggleButton key={value} value={value}>
            {t(`filter_lists.rewrite_scope.${value}`)}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>
      <Hint>{t('filter_lists.rewrite_scope.hint')}</Hint>
    </Stack>
  );
}

function AddFilterListForm() {
  const { t } = useTranslation('settings');
  const defaults: NewFilterList = { name: '', url: '', allowlist: false };
  const form = useForm<NewFilterList>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'url']);
  const add = useActionMutation({
    mutationFn: filterListsApi.add,
    invalidate: INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      noValidate
      aria-label={t('filter_lists.add_title')}
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          add.mutate(values);
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="name"
        size="small"
        label={t('filter_lists.name')}
        rules={{ required: t('filter_lists.required') }}
      />
      <RhfTextField
        control={form.control}
        name="url"
        size="small"
        label={t('filter_lists.url')}
        placeholder={t('filter_lists.url_placeholder')}
        rules={{ required: t('filter_lists.required') }}
        sx={{ flex: 1, minWidth: { md: 320 } }}
      />
      <RhfCheckbox
        control={form.control}
        name="allowlist"
        label={t('filter_lists.exception_list')}
      />
      <BusyButton
        type="submit"
        variant="contained"
        busy={add.isPending}
        busyLabel={t('filter_lists.adding')}
      >
        {t('filter_lists.add')}
      </BusyButton>
    </Stack>
  );
}
