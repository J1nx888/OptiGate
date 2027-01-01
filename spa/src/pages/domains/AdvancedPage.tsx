import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type NewPinExpected,
  type PinExpected,
  pinExpectedApi,
  pinExpectedKeys,
  usePinExpectedQuery,
} from '@/api/endpoints/dnsPinning';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { rulesPath } from '@/pages/rules/sections';
import { healthPath } from '@/pages/system/sections';

const INVALIDATE = [pinExpectedKeys.all];
const EMPTY: NewPinExpected = { cidr: '', note: '' };
// A placeholder: an example, not UI text.
const CIDR_EXAMPLE = '23.246.0.0/18';

/** Domains → Advanced (internal #134 phase 2): destinations that use built-in
 *  addresses on purpose, which DNS-pinned connections' blocking never
 *  refuses and its report shows as expected. */
export function AdvancedPage() {
  const { t } = useTranslation(['domains', 'common']);
  const query = usePinExpectedQuery();
  const confirm = useConfirm();
  const form = useForm<NewPinExpected>({ defaultValues: EMPTY });
  const fieldErrors = useServerFieldErrors(form.setError, ['cidr', 'note']);
  const add = useActionMutation({
    mutationFn: pinExpectedApi.add,
    invalidate: INVALIDATE,
    onError: fieldErrors,
    onSuccess: () => {
      form.reset(EMPTY);
    },
  });
  const remove = useActionMutation({ mutationFn: pinExpectedApi.remove, invalidate: INVALIDATE });
  const columns: Column<PinExpected>[] = [
    {
      id: 'cidr',
      header: t('advanced.columns.cidr'),
      cell: (e) => <code>{e.cidr}</code>,
      sortKind: 'ip',
      sortValue: (e) => e.cidr.split('/')[0] ?? e.cidr,
    },
    { id: 'note', header: t('advanced.columns.note'), cell: (e) => e.note },
    {
      id: 'actions',
      header: '',
      cell: (e) => (
        <Button
          size="small"
          color="error"
          onClick={async () => {
            const ok = await confirm({
              body: t('advanced.confirm_remove', { cidr: e.cidr }),
              confirmLabel: t('common:actions.remove'),
            });
            if (ok) remove.mutate(e.cidr);
          }}
        >
          {t('common:actions.remove')}
        </Button>
      ),
    },
  ];
  return (
    <>
      <BackLink listPath={rulesPath('sites')} listLabel={t('advanced.back')} />
      <Typography variant="h5" component="h1" sx={{ mb: 2 }}>
        {t('advanced.title')}
      </Typography>
      <SectionCard title={t('advanced.expected_title')}>
        <Hint>
          <Trans
            t={t}
            i18nKey="advanced.expected_hint"
            components={{ a: <AppLink to={healthPath('dns-pinning')} /> }}
          />
        </Hint>
        <QueryState query={query}>
          {(data) => (
            <>
              {!data.checking && <Hint>{t('advanced.not_checking')}</Hint>}
              <DataTable
                tableId="pinExpectedTable"
                ariaLabel={t('advanced.expected_title')}
                columns={columns}
                rows={data.entries}
                getRowId={(e) => e.cidr}
                emptyText={t('advanced.empty')}
              />
              <Hint>
                {t('advanced.limit', { count: data.entries.length, max: data.max_entries })}
              </Hint>
            </>
          )}
        </QueryState>
        <Stack
          component="form"
          aria-label={t('advanced.add_title')}
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          noValidate
          sx={{ alignItems: { sm: 'flex-start' } }}
          onSubmit={(e) =>
            void form.handleSubmit((values) => {
              add.mutate(values);
            })(e)
          }
        >
          <RhfTextField
            control={form.control}
            name="cidr"
            label={t('advanced.cidr')}
            placeholder={CIDR_EXAMPLE}
          />
          <RhfTextField control={form.control} name="note" label={t('advanced.note')} />
          <div>
            <Button type="submit" variant="contained" disabled={add.isPending}>
              {t('common:actions.add')}
            </Button>
          </div>
        </Stack>
      </SectionCard>
    </>
  );
}
