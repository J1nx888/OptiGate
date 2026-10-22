import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

interface BulkToolbarProps {
  /** Always-available actions (Download). */
  leading?: ReactNode;
  /** Selection-dependent actions; rendered disabled by the caller when count is 0. */
  children: ReactNode;
  countText: string;
}

export function BulkToolbar({ leading, children, countText }: BulkToolbarProps) {
  const { t } = useTranslation();
  return (
    <Stack
      role="toolbar"
      aria-label={t('bulk_actions')}
      direction="row"
      spacing={1}
      useFlexGap
      sx={{ flexWrap: 'wrap', alignItems: 'center', mb: 1 }}
    >
      {leading}
      {children}
      <Typography variant="body2" color="text.secondary" aria-live="polite">
        {countText}
      </Typography>
    </Stack>
  );
}
