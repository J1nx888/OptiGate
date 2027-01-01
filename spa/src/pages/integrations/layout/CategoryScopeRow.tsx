import type { ComponentProps } from 'react';
import { useTranslation } from 'react-i18next';

import { ListRow } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { CategoryScopeCard } from '../curated/CategoryScopeCard';
import { useNameList } from './useNameList';

/** Which categories also block the Watch page, as a row of Setup. */
export function CategoryScopeRow(props: ComponentProps<typeof CategoryScopeCard>) {
  const { t } = useTranslation('integrations');
  const list = useNameList();
  const { categories, text } = props;
  const title = t('page.categories');
  if (categories.length === 0) {
    return (
      <ListRow hint={text('category_scope.empty')} actions={null}>
        {title}
      </ListRow>
    );
  }

  const letThrough = categories.filter((category) => !category.blocks);
  const state =
    letThrough.length === 0
      ? t('page.categories_all', { count: categories.length })
      : t('page.categories_through', {
          count: letThrough.length,
          names: list(letThrough.map((category) => category.name)),
        });
  return (
    <ChangeRow title={title} state={state}>
      <CategoryScopeCard {...props} />
    </ChangeRow>
  );
}
