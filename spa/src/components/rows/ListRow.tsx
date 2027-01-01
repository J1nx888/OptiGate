import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';

import { Hint } from '@/components/SectionCard';

/** A card's rows, one under the other with a line between. */
export function ListRows({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Stack component="ul" aria-label={label} sx={{ listStyle: 'none', m: 0, p: 0 }}>
      {children}
    </Stack>
  );
}

/** One line of a list: what it is, and its buttons beside it, or under it
 *  where there is no room. */
export function ListRow({
  hint,
  actions,
  below,
  children,
}: {
  hint?: ReactNode;
  actions: ReactNode;
  /** What an action opens, under the whole row. */
  below?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Stack
      component="li"
      direction="row"
      useFlexGap
      sx={{
        flexWrap: 'wrap',
        gap: 1,
        alignItems: 'center',
        justifyContent: 'space-between',
        py: 1,
        '& + &': { borderTop: 1, borderColor: 'divider' },
      }}
    >
      <Box sx={{ minWidth: 0, overflowWrap: 'anywhere' }}>
        {children}
        {hint && <Hint>{hint}</Hint>}
      </Box>
      <Stack
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', gap: 0.5, alignItems: 'center', ml: 'auto' }}
      >
        {actions}
      </Stack>
      {below && <Box sx={{ flexBasis: '100%' }}>{below}</Box>}
    </Stack>
  );
}
