import Button from '@mui/material/Button';
import type { QueryKey } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { UnwatchedApproval } from '@/api/endpoints/integrations';
import type { NoticeResponse } from '@/api/types';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ListRow, ListRows } from '@/components/rows/ListRow';

interface UnwatchedCardProps<T extends UnwatchedApproval> {
  items: T[];
  /** What the list means for this service. */
  hint: string;
  /** The integration's registry key, for the link to each thing on the
   *  service's own site. */
  integration: string;
  /** Its kind and channel, for a service with more than one kind. */
  detail?: (item: T) => string;
  keep: (item: T) => Promise<NoticeResponse>;
  remove: (item: T) => Promise<NoticeResponse>;
  invalidate: QueryKey[];
}

/** Approvals no switched-on child has on their list any more (children can
 *  take things off their own list). Shown only when there are any. A
 *  parent removes the approval or keeps it; a kept one is listed again
 *  after 30 days if still nobody has it. The same card for every
 *  integration (internal #139, internal #226). */
export function UnwatchedCard<T extends UnwatchedApproval>({
  items,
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
  const why = (item: T) =>
    item.removed_by.length > 0
      ? t('unwatched.removed_by', { names: item.removed_by.join(', ') })
      : t('unwatched.for_nobody');
  const howLong = (item: T) => {
    if (item.reminder) return t('unwatched.reminder', { count: item.days });
    return item.days === 0 ? t('unwatched.today') : t('unwatched.days', { count: item.days });
  };
  const askRemove = async (item: T) => {
    const agreed = await confirm({
      title: t('unwatched.remove_title'),
      body: t('unwatched.remove_body', { title: item.title }),
      confirmLabel: t('unwatched.remove'),
      destructive: true,
    });
    if (agreed) removing.mutate(item);
  };

  return (
    <SectionCard title={t('unwatched.title', { count: items.length })} highlight>
      <Hint>{hint}</Hint>
      <ListRows label={t('unwatched.aria')}>
        {items.map((item) => (
          <ListRow
            key={`${item.kind}:${item.target_id}`}
            hint={sentences([detail?.(item) ?? null, why(item), howLong(item)])}
            actions={
              <>
                <Button
                  size="small"
                  variant="outlined"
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
                  onClick={() => void askRemove(item)}
                >
                  {t('unwatched.remove')}
                </Button>
              </>
            }
          >
            <ItemLink integration={integration} kind={item.kind} id={item.target_id}>
              {item.title}
            </ItemLink>
          </ListRow>
        ))}
      </ListRows>
    </SectionCard>
  );
}
