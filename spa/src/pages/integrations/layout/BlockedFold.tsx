import Button from '@mui/material/Button';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ItemLink } from '@/components/ItemLink';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { ListRow, ListRows } from '@/components/rows/ListRow';

export interface BlockedThing {
  kind: string;
  target_id: string;
  title: string;
  created_at: string | null;
}

/** The block list, folded under what is approved. */
export function BlockedFold<T extends BlockedThing>({
  hint,
  integration,
  blocked,
  detail,
  busy,
  onUnblock,
  children,
}: {
  hint: string;
  /** Its registry key, for links to the service's own pages. */
  integration: string;
  blocked: T[];
  /** What kind of thing it is, and what it belongs to. */
  detail: (thing: T) => string;
  busy: boolean;
  onUnblock: (thing: T) => void;
  /** The integration's own way to add to it. */
  children?: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const title = t('page.blocked', { count: blocked.length });
  return (
    <RememberedAccordion id={`${integration}-blocked`} heading="h2" title={title}>
      <Hint sx={{ mb: 1 }}>{hint}</Hint>
      {children}
      {blocked.length > 0 && (
        <ListRows label={title}>
          {blocked.map((thing) => (
            <ListRow
              key={`${thing.kind}:${thing.target_id}`}
              hint={
                <>
                  {detail(thing)}. {t('page.blocked_since')} <Timestamp value={thing.created_at} />
                </>
              }
              actions={
                <Button
                  size="small"
                  variant="outlined"
                  disabled={busy}
                  aria-label={t('page.unblock_named', { title: thing.title })}
                  onClick={() => {
                    onUnblock(thing);
                  }}
                >
                  {t('page.unblock')}
                </Button>
              }
            >
              <ItemLink integration={integration} kind={thing.kind} id={thing.target_id}>
                {thing.title}
              </ItemLink>
            </ListRow>
          ))}
        </ListRows>
      )}
    </RememberedAccordion>
  );
}
