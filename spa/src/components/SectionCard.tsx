import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography, { type TypographyProps } from '@mui/material/Typography';
import { type ReactNode, useContext } from 'react';

import { AtHomeOnly } from './AtHomeOnly';
import { SCROLL_CLEARANCE } from './scrollClearance';
import { SectionNesting } from './sectionNesting';

/** Legacy .hint: small muted helper text. */
export function Hint(props: TypographyProps) {
  return <Typography variant="body2" color="text.secondary" {...props} />;
}

interface SectionCardProps {
  title: ReactNode;
  id?: string;
  actions?: ReactNode;
  highlight?: boolean; // legacy .pending-card
  // Every action in the card works only from the home network (internal #247):
  // away from home the card says so and its controls are disabled.
  atHomeOnly?: boolean;
  children: ReactNode;
}

/** Legacy .card with an h2 heading; inside a folding group, a plain part of it with an h3. */
export function SectionCard({
  title,
  id,
  actions,
  highlight = false,
  atHomeOnly = false,
  children,
}: SectionCardProps) {
  const nested = useContext(SectionNesting);
  const content = (
    <>
      <Stack
        direction="row"
        sx={{
          justifyContent: 'space-between',
          alignItems: 'center',
          mb: 1,
          gap: 1,
          flexWrap: 'wrap',
        }}
      >
        <Typography variant={nested ? 'subtitle1' : 'h6'} component={nested ? 'h3' : 'h2'}>
          {title}
        </Typography>
        {actions}
      </Stack>
      <Stack spacing={1.5}>{atHomeOnly ? <AtHomeOnly>{children}</AtHomeOnly> : children}</Stack>
    </>
  );
  if (nested) return <Box id={id}>{content}</Box>;
  return (
    // clip, not MUI's hidden: it trims the same way but lets a sticky bar inside stick.
    <Card
      id={id}
      sx={{
        mb: 2,
        overflow: 'clip',
        scrollMarginTop: SCROLL_CLEARANCE,
        ...(highlight && { borderColor: 'warning.main', borderWidth: 2 }),
      }}
    >
      <CardContent>{content}</CardContent>
    </Card>
  );
}
