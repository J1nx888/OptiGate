import { useTranslation } from 'react-i18next';

import { useConfirm } from './useConfirm';

/** How a child, device or group is deleted, wherever its page offers it. */
export interface Deletion {
  /** "Delete this child". */
  title: string;
  /** What happens to what is left. */
  hint: string;
  question: string;
  busy: boolean;
  onDelete: () => void;
}

/** Asks the question, then deletes. */
export function useAskToDelete({ question, onDelete }: Deletion) {
  const { t } = useTranslation('common');
  const confirm = useConfirm();
  return async () => {
    if (await confirm({ body: question, confirmLabel: t('actions.delete') })) onDelete();
  };
}
