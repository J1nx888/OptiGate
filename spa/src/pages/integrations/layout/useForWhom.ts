import { useTranslation } from 'react-i18next';

import type { AccessSelection } from '@/api/types';

import { useWhoNames } from './useWhoNames';

/** "For Ava and Ben". Null until the names have loaded. */
export function useForWhom(): (access: AccessSelection) => string | null {
  const { t } = useTranslation('integrations');
  const who = useWhoNames();
  return (access) => {
    const names = who(access);
    return names && t('page.for', { names });
  };
}
