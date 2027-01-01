import Button from '@mui/material/Button';
import type { QueryKey } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import type { NoticeResponse } from '@/api/types';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { rulesPath, type RulesTab } from './sections';

/** Delete, on a rule's own page: asks first, then goes back to its tab. */
export function DeleteRule({
  id,
  name,
  question,
  tab,
  remove,
  invalidate,
}: {
  id: number;
  name: string;
  /** What to ask instead, when deleting it does more than that. */
  question?: string;
  tab: RulesTab;
  remove: (id: number) => Promise<NoticeResponse>;
  invalidate: QueryKey[];
}) {
  const { t } = useTranslation(['rules', 'common']);
  const confirm = useConfirm();
  const navigate = useNavigate();
  const deletion = useActionMutation({
    mutationFn: remove,
    invalidate,
    onSuccess: () => navigate(rulesPath(tab)),
  });
  return (
    <Button
      size="small"
      color="error"
      disabled={deletion.isPending}
      onClick={async () => {
        const ok = await confirm({
          body: question ?? t('confirm_delete', { name }),
          confirmLabel: t('common:actions.delete'),
        });
        if (ok) deletion.mutate(id);
      }}
    >
      {t('common:actions.delete')}
    </Button>
  );
}
