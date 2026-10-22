import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

/** One topic inside a Settings section (legacy .settings-subsection). */
export function Subsection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Stack spacing={1} sx={{ mb: 3 }}>
      <Typography component="h3" variant="subtitle1" sx={{ fontWeight: 600 }}>
        {title}
      </Typography>
      {children}
    </Stack>
  );
}
