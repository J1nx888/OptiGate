import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import type { ApproveInput, ReportRow } from '@/api/endpoints/report';

import { ownScope } from './ownScope';
import { whoOf } from './who';

export interface Answers {
  approve: (input: ApproveInput) => void;
  busy: boolean;
}

/** Allows a blocked row for its own person or device; nothing where there is
 *  nothing to allow, or nobody to allow it for. */
export function AllowButton({
  row,
  what,
  answers,
}: {
  row: ReportRow;
  /** What it is about, for a screen reader. */
  what: string;
  answers: Answers;
}) {
  const { t } = useTranslation('report');
  const scope = ownScope(row);
  if (row.allowed || !row.approvable || scope === null) return null;
  const action =
    row.reason === 'path_not_allowed'
      ? t('allow.review_path')
      : t('allow.for', { name: whoOf(row) });
  return (
    <Button
      size="small"
      variant="contained"
      disabled={answers.busy}
      aria-label={t('happened.action_for', { action, what })}
      onClick={() => {
        answers.approve({ log_id: row.id, scope });
      }}
    >
      {action}
    </Button>
  );
}
