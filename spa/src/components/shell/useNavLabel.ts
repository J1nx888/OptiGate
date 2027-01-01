import { useTranslation } from 'react-i18next';

import { looseT } from '@/i18n/looseT';
import { folderOf, type NavKey, type NavTitleKey } from '@/navigation';

/** A page's name, in the menu and as its title. */
export function useNavLabel(): (key: NavTitleKey) => string {
  const { t } = useTranslation('nav');
  return (key: NavTitleKey) => {
    const folder = folderOf(key);
    return folder ? looseT(t, `${folder}:nav`, folder) : t(key as NavKey);
  };
}
