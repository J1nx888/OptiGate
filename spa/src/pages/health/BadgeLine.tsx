import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

import { StatusChip, type StatusTone } from '@/components/badges';

/** A badge followed by "— text" (the classic `<p><span class="badge">` line). */
export function BadgeLine({
  tone,
  label,
  children,
}: {
  tone: StatusTone;
  label: string;
  children?: ReactNode;
}) {
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'baseline', flexWrap: 'wrap' }}>
      <StatusChip tone={tone} label={label} />
      {children && <Typography component="span">— {children}</Typography>}
    </Stack>
  );
}
