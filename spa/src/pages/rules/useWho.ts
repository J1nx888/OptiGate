import { useTranslation } from 'react-i18next';

import type { Scope } from '@/api/endpoints/allowlist';
import { scopeText } from '@/components/scope';

/** "Everyone", the names, or "No one yet". */
export function useWho() {
  const { t } = useTranslation('rules');
  return (scope: Scope) => scopeText(scope, t('everyone'), t('no_one'));
}
