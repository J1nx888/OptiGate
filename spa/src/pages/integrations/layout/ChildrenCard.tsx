import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';

/** Who the integration is on for, one row per child. */
export function ChildrenCard({ enabled, children }: { enabled: boolean; children: ReactNode[] }) {
  const { t } = useTranslation('integrations');
  return (
    <SectionCard title={t('page.children')}>
      {!enabled && children.length > 0 && <Hint>{t('page.children_off')}</Hint>}
      {children.length > 0 ? (
        <ListRows label={t('page.children')}>{children}</ListRows>
      ) : (
        <Hint>{t('page.no_children')}</Hint>
      )}
    </SectionCard>
  );
}
