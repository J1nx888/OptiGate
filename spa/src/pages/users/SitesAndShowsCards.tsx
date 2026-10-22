import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type Show,
  type ShowInput,
  userKeys,
  usersApi,
  fetchUserDomains,
} from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { type Column, DataTable } from '@/components/DataTable';
import { EntityPicker } from '@/components/EntityPicker';
import { RhfTextField } from '@/components/form/RhfTextField';
import { ItemLink } from '@/components/ItemLink';
import { PagedSitesCard } from '@/components/PagedSitesCard';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

/** This person's own assigned sites, paginated. */
export function AssignedSitesCard({ userId }: { userId: number }) {
  const { t } = useTranslation('users');
  return (
    <PagedSitesCard
      tableId="userSitesTable"
      title={(count) => t('sites.title', { count })}
      ariaLabel={t('sites.aria')}
      emptyText={t('sites.empty')}
      hint={<Trans t={t} i18nKey="sites.hint" components={{ a: <AppLink to="/domains" /> }} />}
      queryKey={(page, perPage) => userKeys.domains(userId, page, perPage)}
      fetchPage={(page, perPage) => fetchUserDomains(userId, page, perPage)}
    />
  );
}

interface ShowForm {
  existing_series_id: string | null;
  url: string;
  name: string;
}

const NO_SHOW: ShowForm = { existing_series_id: null, url: '', name: '' };

/** Approved Crunchyroll shows: remove one, or approve another by picking
 *  one already approved for someone else, or by pasting its URL. */
export function ShowsCard({
  userId,
  shows,
  otherShows,
}: {
  userId: number;
  shows: Show[];
  otherShows: Show[];
}) {
  const { t } = useTranslation(['users', 'common']);
  const confirm = useConfirm();
  const invalidate = [userKeys.detail(userId), userKeys.list()];
  const remove = useActionMutation({ mutationFn: usersApi.removeShow, invalidate });
  const form = useForm<ShowForm>({ defaultValues: NO_SHOW });
  const fieldErrors = useServerFieldErrors(form.setError, ['existing_series_id', 'url', 'name']);
  const approve = useActionMutation({
    mutationFn: usersApi.approveShow,
    invalidate,
    onSuccess: () => {
      form.reset(NO_SHOW);
    },
    onError: fieldErrors,
  });

  const columns: Column<Show>[] = [
    {
      id: 'series_id',
      header: t('shows.columns.series_id'),
      cell: (s) => <code>{s.series_id}</code>,
      sortKind: 'text',
      sortValue: (s) => s.series_id,
    },
    {
      id: 'name',
      header: t('shows.columns.name'),
      cell: (s) => (
        <ItemLink integration="crunchyroll" kind="show" id={s.series_id}>
          {s.series_name}
        </ItemLink>
      ),
      sortKind: 'text',
      sortValue: (s) => s.series_name,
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
              body: t('shows.confirm_remove', { name: s.series_name }),
              confirmLabel: t('common:actions.remove'),
            });
            if (ok) remove.mutate({ id: userId, seriesId: s.series_id });
          }}
        >
          {t('common:actions.remove')}
        </Button>
      ),
    },
  ];

  const submit = form.handleSubmit((v) => {
    const show: ShowInput = v.existing_series_id
      ? { existing_series_id: v.existing_series_id }
      : { url: v.url, name: v.name };
    approve.mutate({ id: userId, show });
  });

  return (
    <SectionCard title={t('shows.title', { count: shows.length })}>
      <DataTable
        tableId="userShowsTable"
        ariaLabel={t('shows.aria')}
        columns={columns}
        rows={shows}
        getRowId={(s) => s.series_id}
        emptyText={t('shows.empty')}
      />
      <Stack
        component="form"
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        noValidate
        aria-label={t('shows.submit')}
        sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}
        onSubmit={(e) => void submit(e)}
      >
        {otherShows.length > 0 && (
          <>
            <Controller
              name="existing_series_id"
              control={form.control}
              render={({ field }) => (
                <div style={{ minWidth: 260 }}>
                  <EntityPicker
                    label={t('shows.picker')}
                    emptyText={t('shows.picker_empty')}
                    options={otherShows.map((s) => ({ id: s.series_id, label: s.series_name }))}
                    value={field.value}
                    onChange={field.onChange}
                  />
                </div>
              )}
            />
            <Hint component="span">{t('shows.or')}</Hint>
          </>
        )}
        <RhfTextField
          control={form.control}
          name="url"
          type="url"
          size="small"
          label={t('shows.url')}
          sx={{ flex: 1, minWidth: 260 }}
        />
        <RhfTextField control={form.control} name="name" size="small" label={t('shows.name')} />
        <Button type="submit" variant="contained" disabled={approve.isPending}>
          {t('shows.submit')}
        </Button>
      </Stack>
      <Hint>{t('shows.hint')}</Hint>
    </SectionCard>
  );
}

/** A new captive-portal password for this person. */
export function ChangePasswordCard({ userId }: { userId: number }) {
  const { t } = useTranslation(['users', 'common']);
  const form = useForm<{ password: string }>({ defaultValues: { password: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['password']);
  const save = useActionMutation({
    mutationFn: usersApi.setPassword,
    onSuccess: () => {
      form.reset({ password: '' });
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('password.title')}>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('password.title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id: userId, password: v.password });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="password"
          type="password"
          size="small"
          autoComplete="new-password"
          label={t('password.label')}
          rules={{ required: t('form.required') }}
        />
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('password.submit')}
        </Button>
      </Stack>
    </SectionCard>
  );
}
