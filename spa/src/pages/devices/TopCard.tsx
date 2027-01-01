import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

import { MoreMenu } from '@/components/MoreMenu';
import { Hint } from '@/components/SectionCard';
import type { Deletion } from '@/hooks/useAskToDelete';

import { NameWithChip } from './NameWithChip';
import type { DeviceException } from './status';

/** The top of a device's or group's page: its name, how it is now, and what a
 *  parent does most. */
export function TopCard({
  name,
  exception,
  needsOwner,
  facts,
  actions,
  deletion,
  children,
}: {
  name: string;
  exception: DeviceException | null;
  needsOwner?: boolean;
  facts: ReactNode;
  actions: ReactNode;
  deletion: Deletion;
  /** What holds for it right now. */
  children: ReactNode;
}) {
  return (
    <Card sx={{ mb: 2 }}>
      <CardContent sx={{ overflowWrap: 'anywhere', '&:last-child': { pb: 2 } }}>
        <Stack direction="row" sx={{ alignItems: 'flex-start', justifyContent: 'space-between' }}>
          <NameWithChip exception={exception} needsOwner={needsOwner}>
            <Typography variant="h5" component="h1">
              {name}
            </Typography>
          </NameWithChip>
          <MoreMenu name={name} deletion={deletion} />
        </Stack>
        <Hint>{facts}</Hint>
        <Box>{children}</Box>
        <Stack
          direction="row"
          useFlexGap
          sx={{ flexWrap: 'wrap', gap: 1, mt: 2, '&:empty': { display: 'none' } }}
        >
          {actions}
        </Stack>
      </CardContent>
    </Card>
  );
}
