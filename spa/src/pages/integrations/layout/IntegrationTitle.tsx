import Typography from '@mui/material/Typography';

import { Hint } from '@/components/SectionCard';

/** An integration's name as its page's heading, and how it is now. */
export function IntegrationTitle({ name, state }: { name: string; state: string }) {
  return (
    <div>
      <Typography variant="h5" component="h1">
        {name}
      </Typography>
      <Hint>{state}</Hint>
    </div>
  );
}
