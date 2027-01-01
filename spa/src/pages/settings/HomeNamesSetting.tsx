import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type LocalName,
  localNameKeys,
  localNamesApi,
  type NewLocalName,
  useLocalNamesQuery,
} from '@/api/endpoints/localNames';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { RICH } from './shared';

const INVALIDATE = [localNameKeys.all];
const EMPTY: NewLocalName = { name: '', answer: '', note: '' };
// Placeholders: examples, not UI text (constants).
const NAME_EXAMPLE = 'printer.home';
const ANSWER_EXAMPLE = '192.168.1.50';

/** Names OptiGate's DNS server answers itself for every device (a printer, a NAS). */
export function HomeNamesSetting() {
  const { t } = useTranslation(['settings', 'common']);
  const query = useLocalNamesQuery();
  const confirm = useConfirm();
  const form = useForm<NewLocalName>({ defaultValues: EMPTY });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'answer', 'note']);
  const add = useActionMutation({
    mutationFn: localNamesApi.add,
    invalidate: INVALIDATE,
    onError: fieldErrors,
    onSuccess: () => {
      form.reset(EMPTY);
    },
  });
  const remove = useActionMutation({ mutationFn: localNamesApi.remove, invalidate: INVALIDATE });
  const columns: Column<LocalName>[] = [
    {
      id: 'name',
      header: t('local_names.columns.name'),
      cell: (n) => <code>{n.name}</code>,
      sortKind: 'text',
      sortValue: (n) => n.name,
    },
    {
      id: 'answer',
      header: t('local_names.columns.answer'),
      cell: (n) => <code>{n.answer}</code>,
      sortKind: 'text',
      sortValue: (n) => n.answer,
    },
    { id: 'note', header: t('local_names.columns.note'), cell: (n) => n.note },
    {
      id: 'actions',
      header: '',
      cell: (n) => (
        <Button
          size="small"
          color="error"
          onClick={async () => {
            const ok = await confirm({
              body: t('local_names.confirm_remove', { name: n.name }),
              confirmLabel: t('common:actions.remove'),
            });
            if (ok) remove.mutate(n.id);
          }}
        >
          {t('common:actions.remove')}
        </Button>
      ),
    },
  ];
  return (
    <AtHomeOnly>
      <Hint>{t('local_names.summary')}</Hint>
      <MoreDetails>
        <Hint>
          <Trans t={t} i18nKey="local_names.hint" components={RICH} />
        </Hint>
      </MoreDetails>
      <QueryState query={query}>
        {(data) => (
          <>
            <Hint>
              {data.optigate_address ? (
                <Trans
                  t={t}
                  i18nKey="local_names.optigate"
                  values={{ hostname: data.optigate_hostname, address: data.optigate_address }}
                  components={RICH}
                />
              ) : (
                <Trans
                  t={t}
                  i18nKey="local_names.optigate_no_address"
                  values={{ hostname: data.optigate_hostname }}
                  components={RICH}
                />
              )}
            </Hint>
            <DataTable
              tableId="localNamesTable"
              ariaLabel={t('local_names.aria')}
              columns={columns}
              rows={data.items}
              getRowId={(n) => n.id}
              emptyText={t('local_names.empty')}
            />
          </>
        )}
      </QueryState>
      <Stack
        component="form"
        aria-label={t('local_names.add_title')}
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
          name="name"
          label={t('local_names.name')}
          placeholder={NAME_EXAMPLE}
        />
        <RhfTextField
          control={form.control}
          name="answer"
          label={t('local_names.answer')}
          placeholder={ANSWER_EXAMPLE}
        />
        <RhfTextField control={form.control} name="note" label={t('local_names.note')} />
        <div>
          <Button type="submit" variant="contained" disabled={add.isPending}>
            {t('common:actions.add')}
          </Button>
        </div>
      </Stack>
    </AtHomeOnly>
  );
}
