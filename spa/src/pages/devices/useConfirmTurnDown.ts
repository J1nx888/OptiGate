import { useTranslation } from 'react-i18next';

import { useConfirm } from '@/hooks/useConfirm';

import type { NamedApp } from './AppName';

/** Asks before turning apps down, saying what happens to them on the
 *  phones of `who`. Resolves to true only if the parent confirmed. */
export function useConfirmTurnDown() {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  return (apps: NamedApp[], who: string) => {
    const [only] = apps;
    if (only && apps.length === 1) {
      return confirm({
        title: t('apps.down_confirm.title', { app: only.label }),
        body: t(
          only.preloaded ? 'apps.down_confirm.body_hidden' : 'apps.down_confirm.body_removed',
          { name: who },
        ),
        confirmLabel: t('apps.not_approve'),
      });
    }
    return confirm({
      title: t('apps.down_many.title', { count: apps.length }),
      body: t('apps.down_many.body', { name: who }),
      points: apps.map((app) => app.label),
      confirmLabel: t('apps.not_approve'),
    });
  };
}
