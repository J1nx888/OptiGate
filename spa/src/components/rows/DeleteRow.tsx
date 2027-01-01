import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { ListRow } from '@/components/rows/ListRow';
import { type Deletion, useAskToDelete } from '@/hooks/useAskToDelete';

/** The last row about a child, device or group: deletes it, after asking. */
export function DeleteRow({ deletion }: { deletion: Deletion }) {
  const { t } = useTranslation('common');
  const ask = useAskToDelete(deletion);
  return (
    <ListRow
      hint={deletion.hint}
      actions={
        <Button
          size="small"
          variant="outlined"
          color="error"
          aria-label={deletion.title}
          disabled={deletion.busy}
          onClick={() => void ask()}
        >
          {t('actions.delete')}
        </Button>
      }
    >
      {deletion.title}
    </ListRow>
  );
}
