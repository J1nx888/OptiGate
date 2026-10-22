import Chip, { type ChipProps } from '@mui/material/Chip';
import { useTranslation } from 'react-i18next';

export type DomainMode = 'splice' | 'bump' | 'trusted';

const MODE_COLOR: Record<DomainMode, ChipProps['color']> = {
  splice: 'success',
  bump: 'error',
  trusted: 'default',
};

/** Legacy .badge.mode-* */
export function ModeChip({ mode }: { mode: DomainMode }) {
  const { t } = useTranslation();
  return (
    <Chip size="small" variant="outlined" color={MODE_COLOR[mode]} label={t(`mode.${mode}`)} />
  );
}

export type StatusTone = 'allowed' | 'blocked' | 'pending' | 'neutral';
const TONE_COLOR: Record<StatusTone, ChipProps['color']> = {
  allowed: 'success',
  blocked: 'error',
  pending: 'warning',
  neutral: 'default',
};

/** Legacy .badge.allowed / .blocked / .pending */
export function StatusChip({
  tone,
  label,
  title,
}: {
  tone: StatusTone;
  label: string;
  title?: string;
}) {
  return <Chip size="small" color={TONE_COLOR[tone]} label={label} title={title} />;
}
