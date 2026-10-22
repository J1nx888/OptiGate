import Link from '@mui/material/Link';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';

interface ItemLinkProps {
  /** The integration's registry key, such as "youtube". */
  integration: string;
  kind: string;
  id: string | null | undefined;
  children: ReactNode;
}

/** An approved thing, linked to its page on the service itself, from the
 *  integration registry's admin links (internal #228). Plain text when the
 *  registry has no link for it or it has no id. */
export function ItemLink({ integration, kind, id, children }: ItemLinkProps) {
  const { t } = useTranslation();
  const template = useMetaQuery().data?.admin_links[integration]?.[kind];

  if (!template || !id) return <>{children}</>;

  const encoded = encodeURIComponent(id);

  return (
    <Link
      href={template.replace(/\{id\}/g, () => encoded)}
      target="_blank"
      rel="noopener noreferrer"
      title={t('item_link.title')}
    >
      {children}
    </Link>
  );
}
