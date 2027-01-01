import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { CRUNCHYROLL_INVALIDATE } from '@/api/endpoints/integrations';
import { type Show, usersApi } from '@/api/endpoints/users';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ShowFields } from '@/components/ShowFields';
import { NO_SHOW, SHOW_FIELD_NAMES, type ShowFieldValues, showInput } from '@/components/showForm';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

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
  // The Crunchyroll page lists every person's shows too.
  const invalidate = CRUNCHYROLL_INVALIDATE;
  const remove = useActionMutation({ mutationFn: usersApi.removeShow, invalidate });
  const form = useForm<ShowFieldValues>({ defaultValues: NO_SHOW });
  const fieldErrors = useServerFieldErrors(form.setError, [...SHOW_FIELD_NAMES]);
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
    approve.mutate({ id: userId, show: showInput(v) });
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
        <ShowFields
          control={form.control}
          known={otherShows}
          pickerLabel={t('shows.picker')}
          pickerEmpty={t('shows.picker_empty')}
        />
        <Button type="submit" variant="contained" disabled={approve.isPending}>
          {t('shows.submit')}
        </Button>
      </Stack>
      <Hint>{t('shows.hint')}</Hint>
    </SectionCard>
  );
}
