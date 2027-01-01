import Box from '@mui/material/Box';
import type { ReactNode } from 'react';

const LIST = { m: 0, pl: 3, '& li': { mb: 0.75 } };

/** A help page's numbered steps. */
export function Steps({ children }: { children: ReactNode }) {
  return (
    <Box component="ol" sx={LIST}>
      {children}
    </Box>
  );
}

/** A help page's bulleted points. */
export function Points({ children }: { children: ReactNode }) {
  return (
    <Box component="ul" sx={LIST}>
      {children}
    </Box>
  );
}
