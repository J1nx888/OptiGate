import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography, { type TypographyProps } from '@mui/material/Typography';
import type { ReactNode } from 'react';

/** Legacy .hint: small muted helper text. */
export function Hint(props: TypographyProps) {
  return <Typography variant="body2" color="text.secondary" {...props} />;
}

interface SectionCardProps {
  title: ReactNode;
  id?: string;
  actions?: ReactNode;
  highlight?: boolean; // legacy .pending-card
  children: ReactNode;
}

/** Legacy .card with an h2 heading. */
export function SectionCard({ title, id, actions, highlight = false, children }: SectionCardProps) {
  return (
    <Card id={id} sx={{ mb: 2, ...(highlight && { borderColor: 'warning.main', borderWidth: 2 }) }}>
      <CardContent>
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
          <Typography variant="h6" component="h2">
            {title}
          </Typography>
          {actions}
        </Stack>
        <Stack spacing={1.5}>{children}</Stack>
      </CardContent>
    </Card>
  );
}
