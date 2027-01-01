import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { ListRow } from '@/components/rows/ListRow';

/** One request: what for, by whom and when, with its answers. */
export function RequestRow({
  heading,
  about,
  child,
  askedAt,
  actions,
  below,
  children,
}: {
  heading: ReactNode;
  /** What kind of thing it is, and what an answer does when that isn't plain. */
  about: ReactNode;
  /** The name of who asked. */
  child: string;
  askedAt: string | null;
  actions: ReactNode;
  /** What an action opens. */
  below?: ReactNode;
  /** What else a parent should know or fill in before answering. */
  children?: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  return (
    <ListRow actions={actions} below={below}>
      {heading}
      <Hint component="div">{about}</Hint>
      <Hint component="div">
        {t('page.asked', { name: child })} <Timestamp value={askedAt} />
      </Hint>
      {children}
    </ListRow>
  );
}
