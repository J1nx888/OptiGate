import { useTranslation } from 'react-i18next';

import type { AlertGroup } from './AlertGroup';

/** What the alerts are and who with, never what they say. */
export function AlertTitle({ group }: { group: AlertGroup }) {
  const { t } = useTranslation('away');
  const { kind, category, found_in: medium, party } = group.newest;
  const count = group.alerts.length;
  const type = group.selfHarm ? 'self_harm' : category;
  const what = t(`safety.alerts.kind.${kind}`, {
    count,
    category: type === null ? '' : t(`safety.alerts.category.${type}`, { defaultValue: type }),
  });

  if (medium === null) return <>{what}</>;
  if (count > 1) {
    return (
      <>
        {party === null
          ? t('safety.alerts.title_several', { what, count })
          : t('safety.alerts.title_several_with', { what, count, party })}
      </>
    );
  }
  return (
    <>
      {medium === 'text' && party !== null
        ? t('safety.alerts.title_text_with', { what, party })
        : t(`safety.alerts.title_in.${medium}`, { what })}
    </>
  );
}
