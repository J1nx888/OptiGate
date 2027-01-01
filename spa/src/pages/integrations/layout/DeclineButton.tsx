import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

/** Says no to a request. */
export function DeclineButton({
  title,
  busy,
  onDecline,
}: {
  /** What was asked for, for a reader who can't see the row. */
  title?: string;
  busy: boolean;
  onDecline: () => void;
}) {
  const { t } = useTranslation('integrations');
  return (
    <Button
      size="small"
      color="error"
      disabled={busy}
      aria-label={title && t('page.decline_named', { title })}
      onClick={onDecline}
    >
      {t('page.decline')}
    </Button>
  );
}
