import { useTranslation } from 'react-i18next';

import type { AccessSelection } from '@/api/types';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { AccessForm } from './AccessForm';
import { useWhoNames } from './useWhoNames';

/** Who an approved thing is for, as a row of its settings. */
export function WhoRow({
  title,
  access,
  busy,
  onSave,
}: {
  /** The approved thing. */
  title: string;
  access: AccessSelection;
  busy: boolean;
  onSave: (access: AccessSelection) => void;
}) {
  const { t } = useTranslation('integrations');
  const who = useWhoNames();
  return (
    <ChangeRow title={t('page.who')} what={t('page.who_title', { title })} state={who(access)}>
      <AccessForm access={access} busy={busy} onSave={onSave} />
    </ChangeRow>
  );
}
