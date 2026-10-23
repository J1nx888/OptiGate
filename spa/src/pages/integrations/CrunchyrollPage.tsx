import { faXmark } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Chip from '@mui/material/Chip';
import FormControl from '@mui/material/FormControl';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import FormHelperText from '@mui/material/FormHelperText';
import FormLabel from '@mui/material/FormLabel';
import IconButton from '@mui/material/IconButton';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type ApprovalInput,
  type CrunchyrollSeries,
  type CrunchyrollView,
  crunchyrollApi,
  integrationKeys,
  type RequiredDomain,
  type UnwatchedApproval,
  useCrunchyrollQuery,
} from '@/api/endpoints/integrations';
import { userKeys } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { ModeChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { EntityPicker } from '@/components/EntityPicker';
import { RhfTextField } from '@/components/form/RhfTextField';
import { ItemLink } from '@/components/ItemLink';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import {
  CrunchyrollOnCard,
  CrunchyrollPeopleCard,
  CrunchyrollSetupCard,
} from './CrunchyrollSwitch';
import { UnwatchedCard } from './UnwatchedCard';

// Show counts on the Users pages change too.
const INVALIDATE = [integrationKeys.crunchyroll, userKeys.all];

/** Every user's Crunchyroll show approvals in one place (legacy
 *  /integrations/crunchyroll, the internal planning notes). Off by default (internal #172):
 *  until it is turned on the page is only the setup card. */
export function CrunchyrollPage() {
  const query = useCrunchyrollQuery();
  return (
    <QueryState query={query}>
      {(data) =>
        data.enabled ? (
          <>
            <CrunchyrollOnCard view={data} />
            <CrunchyrollPeopleCard people={data.users} />
            <UnwatchedShowsCard items={data.unwatched} />
            <ApprovedShowsCard series={data.series} />
            <ApproveShowCard data={data} />
            <RequiredDomainsCard domains={data.required_domains} />
          </>
        ) : (
          <CrunchyrollSetupCard view={data} />
        )
      }
    </QueryState>
  );
}

/** Shows nobody switched on still has on their Kids Dashboard list (internal #226). */
function UnwatchedShowsCard({ items }: { items: UnwatchedApproval[] }) {
  const { t } = useTranslation('integrations');

  return (
    <UnwatchedCard
      items={items}
      tableId="crunchyroll-unwatched"
      hint={t('crunchyroll.unwatched.hint')}
      integration="crunchyroll"
      keep={(item) => crunchyrollApi.keepUnwatched(item.target_id)}
      remove={(item) => crunchyrollApi.removeAll(item.target_id)}
      invalidate={INVALIDATE}
    />
  );
}

function ApprovedShowsCard({ series }: { series: CrunchyrollSeries[] }) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const removeOne = useActionMutation({
    mutationFn: crunchyrollApi.removeOne,
    invalidate: INVALIDATE,
  });
  const removeAll = useActionMutation({
    mutationFn: crunchyrollApi.removeAll,
    invalidate: INVALIDATE,
  });
  const columns: Column<CrunchyrollSeries>[] = [
    {
      id: 'series',
      header: t('crunchyroll.columns.series'),
      cell: (s) => (
        <>
          <ItemLink integration="crunchyroll" kind="show" id={s.series_id}>
            {s.series_name}
          </ItemLink>
          <Hint component="div">
            <code>{s.series_id}</code>
          </Hint>
        </>
      ),
      sortKind: 'text',
      sortValue: (s) => s.series_name,
    },
    {
      id: 'users',
      header: t('crunchyroll.columns.approved_for'),
      cell: (s) => (
        <Stack direction="row" spacing={0.5} useFlexGap sx={{ flexWrap: 'wrap' }}>
          {s.users.map((u) => (
            // A plain (non-interactive) chip holding a labelled button, like
            // the classic page's per-user "×".
            <Chip
              key={u.id}
              size="small"
              label={
                <Stack direction="row" sx={{ alignItems: 'center' }}>
                  {u.name}
                  <IconButton
                    size="small"
                    aria-label={t('crunchyroll.remove_for', { name: u.name })}
                    title={t('crunchyroll.remove_for', { name: u.name })}
                    disabled={removeOne.isPending}
                    onClick={() => {
                      removeOne.mutate({ seriesId: s.series_id, userId: u.id });
                    }}
                    sx={{ ml: 0.25, mr: -0.75, p: 0.25 }}
                  >
                    <FontAwesomeIcon icon={faXmark} size="xs" />
                  </IconButton>
                </Stack>
              }
            />
          ))}
        </Stack>
      ),
      sortKind: 'num',
      sortValue: (s) => s.users.length,
    },
    {
      id: 'actions',
      header: '',
      cell: (s) => (
        <Button
          size="small"
          color="error"
          onClick={async () => {
            const ok = await confirm({
              body: t('crunchyroll.confirm_remove_all', {
                name: s.series_name,
                count: s.users.length,
              }),
              confirmLabel: t('crunchyroll.remove_all'),
            });
            if (ok) removeAll.mutate(s.series_id);
          }}
        >
          {t('crunchyroll.remove_all')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('crunchyroll.approved_title', { count: series.length })}>
      <DataTable
        tableId="crunchyrollShowsTable"
        ariaLabel={t('crunchyroll.approved_aria')}
        columns={columns}
        rows={series}
        getRowId={(s) => s.series_id}
        emptyText={t('crunchyroll.empty')}
      />
    </SectionCard>
  );
}

interface ApproveForm {
  existing_series_id: string | null;
  url: string;
  name: string;
  user_ids: number[];
}

const EMPTY: ApproveForm = { existing_series_id: null, url: '', name: '', user_ids: [] };

function ApproveShowCard({ data }: { data: CrunchyrollView }) {
  const { t } = useTranslation('integrations');
  const form = useForm<ApproveForm>({ defaultValues: EMPTY });
  const fieldErrors = useServerFieldErrors(form.setError, [
    'existing_series_id',
    'url',
    'name',
    'user_ids',
  ]);
  const approve = useActionMutation({
    mutationFn: crunchyrollApi.approve,
    invalidate: INVALIDATE,
    onSuccess: () => {
      form.reset(EMPTY);
    },
    onError: fieldErrors,
  });

  if (!data.users.length) {
    return (
      <SectionCard title={t('crunchyroll.approve_title')}>
        <Hint>
          <Trans t={t} i18nKey="crunchyroll.no_users" components={{ a: <AppLink to="/users" /> }} />
        </Hint>
      </SectionCard>
    );
  }

  const submit = form.handleSubmit((v) => {
    const input: ApprovalInput = v.existing_series_id
      ? { user_ids: v.user_ids, existing_series_id: v.existing_series_id }
      : { user_ids: v.user_ids, url: v.url, name: v.name };
    approve.mutate(input);
  });

  return (
    <SectionCard title={t('crunchyroll.approve_title')}>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('crunchyroll.approve_title')}
        onSubmit={(e) => void submit(e)}
      >
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={1}
          useFlexGap
          sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}
        >
          {data.known_series.length > 0 && (
            <>
              <Controller
                name="existing_series_id"
                control={form.control}
                render={({ field }) => (
                  <div style={{ minWidth: 260 }}>
                    <EntityPicker
                      label={t('crunchyroll.pick_known')}
                      emptyText={t('crunchyroll.pick_empty')}
                      options={data.known_series.map((s) => ({
                        id: s.series_id,
                        label: s.series_name,
                      }))}
                      value={field.value}
                      onChange={field.onChange}
                    />
                  </div>
                )}
              />
              <Hint component="span">{t('crunchyroll.or')}</Hint>
            </>
          )}
          <RhfTextField
            control={form.control}
            name="url"
            type="url"
            size="small"
            label={t('crunchyroll.url')}
            sx={{ flex: 1, minWidth: 260 }}
          />
          <RhfTextField
            control={form.control}
            name="name"
            size="small"
            label={t('crunchyroll.name')}
          />
        </Stack>
        <Controller
          name="user_ids"
          control={form.control}
          render={({ field, fieldState }) => (
            <FormControl component="fieldset" error={Boolean(fieldState.error)}>
              <FormLabel component="legend">{t('crunchyroll.approve_for')}</FormLabel>
              <FormGroup row>
                {data.users.map((u) => (
                  <FormControlLabel
                    key={u.id}
                    label={u.display_name}
                    control={
                      <Checkbox
                        checked={field.value.includes(u.id)}
                        onChange={(e) => {
                          field.onChange(
                            e.target.checked
                              ? [...field.value, u.id]
                              : field.value.filter((id) => id !== u.id),
                          );
                        }}
                      />
                    }
                  />
                ))}
              </FormGroup>
              {fieldState.error && <FormHelperText>{fieldState.error.message}</FormHelperText>}
            </FormControl>
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={approve.isPending}>
            {t('crunchyroll.submit')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('crunchyroll.approve_hint')}</Hint>
    </SectionCard>
  );
}

function RequiredDomainsCard({ domains }: { domains: RequiredDomain[] }) {
  const { t } = useTranslation(['integrations', 'common']);
  const columns: Column<RequiredDomain>[] = [
    {
      id: 'pattern',
      header: t('crunchyroll.columns_required.pattern'),
      cell: (d) => <PatternText display={d.pattern_display} isRegex={d.is_regex} />,
      sortKind: 'text',
      sortValue: (d) => d.pattern_display,
    },
    {
      id: 'mode',
      header: t('crunchyroll.columns_required.mode'),
      cell: (d) => <ModeChip mode={d.mode} />,
      sortKind: 'text',
      sortValue: (d) => d.mode,
    },
    {
      id: 'note',
      header: t('crunchyroll.columns_required.note'),
      cell: (d) => d.note ?? '',
      sortKind: 'text',
      sortValue: (d) => d.note,
    },
    {
      id: 'manage',
      header: '',
      cell: (d) => <AppLink to={`/domains/${d.id}`}>{t('common:actions.manage')}</AppLink>,
    },
  ];
  return (
    <SectionCard title={t('crunchyroll.required_title', { count: domains.length })}>
      <Hint>
        <Trans t={t} i18nKey="crunchyroll.required_hint" components={{ code: <code /> }} />
      </Hint>
      <DataTable
        tableId="requiredDomainsTable"
        ariaLabel={t('crunchyroll.required_aria')}
        columns={columns}
        rows={domains}
        getRowId={(d) => d.id}
        emptyText=""
      />
    </SectionCard>
  );
}
