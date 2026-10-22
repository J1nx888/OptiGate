import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import type { QueryKey } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { UnwatchedApproval } from '@/api/endpoints/integrations';
import type { NoticeResponse } from '@/api/types';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

interface UnwatchedCardProps<T extends UnwatchedApproval> {
  items: T[];
  tableId: string;
  /** What the list means for this service. */
  hint: string;
  /** The integration's registry key, for the link to each thing on the
   *  service's own site. */
  integration: string;
  /** A line under its title, such as its kind and channel. */
  detail?: (item: T) => ReactNode;
  keep: (item: T) => Promise<NoticeResponse>;
  remove: (item: T) => Promise<NoticeResponse>;
  invalidate: QueryKey[];
}

/** Approvals no switched-on person has on their list any more (kids can
 *  take things off their own list). Shown only when there are any. A
 *  parent removes the approval or keeps it; a kept one is listed again
 *  after 30 days if still nobody has it. The same card for every
 *  integration (internal #139, internal #226). */
export function UnwatchedCard<T extends UnwatchedApproval>({
  items,
  tableId,
  hint,
  integration,
  detail,
  keep,
  remove,
  invalidate,
}: UnwatchedCardProps<T>) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const keeping = useActionMutation({ mutationFn: keep, invalidate });
  const removing = useActionMutation({ mutationFn: remove, invalidate });

  if (items.length === 0) return null;

  const busy = keeping.isPending || removing.isPending;
  const columns: Column<T>[] = [
    {
      id: 'what',
      header: t('unwatched.what'),
      cell: (item) => (
        <>
          <ItemLink integration={integration} kind={item.kind} id={item.target_id}>
            {item.title}
          </ItemLink>
          {detail && <Hint component="div">{detail(item)}</Hint>}
        </>
      ),
    },
    {
      id: 'why',
      header: t('unwatched.why'),
      cell: (item) => (
        <>
          {item.removed_by.length > 0
            ? t('unwatched.removed_by', { names: item.removed_by.join(', ') })
            : t('unwatched.for_nobody')}
          <Hint component="div">
            {item.reminder
              ? t('unwatched.reminder', { count: item.days })
              : item.days === 0
                ? t('unwatched.today')
                : t('unwatched.days', { count: item.days })}
          </Hint>
        </>
      ),
    },
    {
      id: 'actions',
      header: '',
      cell: (item) => (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Button
            size="small"
            disabled={busy}
            aria-label={t('unwatched.keep_named', { title: item.title })}
            onClick={() => {
              keeping.mutate(item);
            }}
          >
            {t('unwatched.keep')}
          </Button>
          <Button
            size="small"
            color="error"
            disabled={busy}
            aria-label={t('unwatched.remove_named', { title: item.title })}
            onClick={async () => {
              if (
                await confirm({
                  title: t('unwatched.remove_title'),
                  body: t('unwatched.remove_body', { title: item.title }),
                  confirmLabel: t('unwatched.remove'),
                  destructive: true,
                })
              ) {
                removing.mutate(item);
              }
            }}
          >
            {t('unwatched.remove')}
          </Button>
        </Stack>
      ),
    },
  ];

  return (
    <SectionCard title={t('unwatched.title', { count: items.length })} highlight>
      <Hint>{hint}</Hint>
      <DataTable
        tableId={tableId}
        ariaLabel={t('unwatched.aria')}
        columns={columns}
        rows={items}
        getRowId={(item) => `${item.kind}:${item.target_id}`}
        emptyText=""
      />
    </SectionCard>
  );
}
