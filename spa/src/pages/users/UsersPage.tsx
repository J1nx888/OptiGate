import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { lookupKeys } from '@/api/endpoints/lookups';
import {
  type NewUser,
  type UserRow,
  userKeys,
  usersApi,
  useUsersQuery,
} from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { BulkToolbar } from '@/components/BulkToolbar';
import { type Column, DataTable } from '@/components/DataTable';
import { DownloadButton } from '@/components/DownloadButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

const USERNAME_PATTERN = /^[A-Za-z0-9_.-]+$/;
const NEW_USER: NewUser = { username: '', display_name: '', password: '' };

/** Kid accounts (captive-portal logins), legacy /users (the internal planning notes). */
export function UsersPage() {
  const { t } = useTranslation(['users', 'common']);
  const query = useUsersQuery();
  const confirm = useConfirm();
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const [filter, setFilter] = useState('');
  const ids = [...selected].map(Number);
  const invalidate = [userKeys.all, lookupKeys.entities];
  const clearSelection = () => {
    setSelected(new Set());
  };

  const bulkDelete = useActionMutation({
    mutationFn: usersApi.bulkDelete,
    invalidate,
    onSuccess: clearSelection,
  });
  const bulkPause = useActionMutation({ mutationFn: usersApi.bulkPause, invalidate });
  const bulkResume = useActionMutation({ mutationFn: usersApi.bulkResume, invalidate });
  const removeOne = useActionMutation({ mutationFn: usersApi.remove, invalidate });
  const dismissBanner = useActionMutation({
    mutationFn: usersApi.dismissCertBanner,
    invalidate: [userKeys.list()],
  });

  const form = useForm<NewUser>({ defaultValues: NEW_USER });
  const fieldErrors = useServerFieldErrors(form.setError, ['username', 'display_name', 'password']);
  const create = useActionMutation({
    mutationFn: usersApi.create,
    invalidate,
    onSuccess: () => {
      form.reset(NEW_USER);
    },
    onError: fieldErrors,
  });

  const columns: Column<UserRow>[] = [
    {
      id: 'username',
      header: t('columns.username'),
      cell: (u) => <code>{u.username}</code>,
      sortKind: 'text',
      sortValue: (u) => u.username,
      filterValue: (u) => u.username,
    },
    {
      id: 'display_name',
      header: t('columns.display_name'),
      cell: (u) => u.display_name,
      sortKind: 'text',
      sortValue: (u) => u.display_name,
      filterValue: (u) => u.display_name,
    },
    {
      id: 'sites',
      header: t('columns.sites'),
      cell: (u) => (
        <AppLink to={`/domains?target=user:${u.id}`}>
          {t('sites_assigned', { count: u.domain_count })}
        </AppLink>
      ),
      sortKind: 'num',
      sortValue: (u) => u.domain_count,
    },
    {
      id: 'shows',
      header: t('columns.shows'),
      cell: (u) => t('shows_approved', { count: u.show_count }),
      sortKind: 'num',
      sortValue: (u) => u.show_count,
    },
    {
      id: 'actions',
      header: '',
      cell: (u) => (
        <Stack direction="row" spacing={1}>
          {/* Same (migrated) area, so a plain router link. */}
          <Button size="small" component={RouterLink} to={`/users/${u.id}`}>
            {t('common:actions.manage')}
          </Button>
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('confirm_delete_one', { username: u.username }),
                confirmLabel: t('common:actions.delete'),
              });
              if (ok) removeOne.mutate(u.id);
            }}
          >
            {t('common:actions.delete')}
          </Button>
        </Stack>
      ),
    },
  ];

  return (
    <QueryState query={query}>
      {(data) => (
        <>
          {!data.cert_banner_dismissed && (
            <Alert severity="info" sx={{ mb: 2 }}>
              <strong>{t('cert_banner.title')}</strong> {t('cert_banner.body')}
              <Stack direction="row" spacing={1} sx={{ my: 1 }}>
                <Button size="small" variant="contained" href="/ca-cert">
                  {t('cert_banner.download')}
                </Button>
                <Button
                  size="small"
                  disabled={dismissBanner.isPending}
                  onClick={() => {
                    dismissBanner.mutate(undefined);
                  }}
                >
                  {t('cert_banner.dismiss')}
                </Button>
              </Stack>
              {t('cert_banner.dismiss_hint')}
            </Alert>
          )}

          <SectionCard title={t('list.title', { count: data.items.length })}>
            {data.items.length > 0 && (
              <>
                <BulkToolbar
                  leading={<DownloadButton href="/users/export.csv" label={t('download')} />}
                  countText={
                    ids.length ? t('selected', { count: ids.length }) : t('selection_hint')
                  }
                >
                  <Button
                    size="small"
                    disabled={!ids.length || bulkResume.isPending}
                    onClick={() => {
                      bulkResume.mutate(ids);
                    }}
                  >
                    {t('common:actions.enable')}
                  </Button>
                  <Button
                    size="small"
                    disabled={!ids.length || bulkPause.isPending}
                    onClick={() => {
                      bulkPause.mutate(ids);
                    }}
                  >
                    {t('common:actions.disable')}
                  </Button>
                  <Button
                    size="small"
                    color="error"
                    disabled={!ids.length || bulkDelete.isPending}
                    onClick={async () => {
                      const ok = await confirm({
                        body: t('confirm_delete_many'),
                        confirmLabel: t('common:actions.delete'),
                      });
                      if (ok) bulkDelete.mutate(ids);
                    }}
                  >
                    {t('common:actions.delete')}
                  </Button>
                </BulkToolbar>
                <Hint>{t('enable_disable_hint')}</Hint>
                <TextField
                  type="search"
                  size="small"
                  value={filter}
                  onChange={(e) => {
                    setFilter(e.target.value);
                  }}
                  placeholder={t('search')}
                  helperText={t('common:status.search_tips')}
                  slotProps={{ htmlInput: { 'aria-label': t('search') } }}
                  sx={{ maxWidth: 480 }}
                />
              </>
            )}
            <DataTable
              tableId="usersTable"
              ariaLabel={t('list.aria')}
              columns={columns}
              rows={data.items}
              getRowId={(u) => u.id}
              selectable
              selected={selected}
              onSelectedChange={setSelected}
              filterText={filter}
              emptyText={t('empty')}
            />
            <Stack
              component="form"
              direction={{ xs: 'column', sm: 'row' }}
              spacing={1}
              useFlexGap
              noValidate
              aria-label={t('form.submit')}
              onSubmit={(e) =>
                void form.handleSubmit((values) => {
                  create.mutate(values);
                })(e)
              }
            >
              <RhfTextField
                control={form.control}
                name="username"
                size="small"
                label={t('form.username')}
                placeholder={t('form.username_placeholder')}
                autoComplete="off"
                rules={{
                  required: t('form.required'),
                  pattern: { value: USERNAME_PATTERN, message: t('form.username_rule') },
                }}
              />
              <RhfTextField
                control={form.control}
                name="display_name"
                size="small"
                label={t('form.display_name')}
                placeholder={t('form.display_name_placeholder')}
                autoComplete="off"
              />
              <RhfTextField
                control={form.control}
                name="password"
                size="small"
                type="password"
                autoComplete="new-password"
                label={t('form.password')}
                rules={{ required: t('form.required') }}
              />
              <Button type="submit" variant="contained" disabled={create.isPending}>
                {t('form.submit')}
              </Button>
            </Stack>
            <Hint>{t('form.hint')}</Hint>
          </SectionCard>
        </>
      )}
    </QueryState>
  );
}
