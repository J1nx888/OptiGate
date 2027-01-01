import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { Hint } from '@/components/SectionCard';

import type { MoreSearchesText } from './text';

const EXTRA = { min: 1, max: 100 };

/** Extra searches for one child, for today only. */
export function MoreSearchesForm({
  text,
  used,
  perDay,
  extraToday,
  busy,
  onGive,
}: {
  text: MoreSearchesText;
  /** Searches they made today. */
  used: number;
  /** What they have every day. */
  perDay: number;
  /** What they were given on top for today. */
  extraToday: number;
  busy: boolean;
  onGive: (extra: number) => void;
}) {
  const [extra, setExtra] = useState(String(Math.max(EXTRA.min, perDay)));
  const count = Number(extra);
  const valid = Number.isInteger(count) && count >= EXTRA.min && count <= EXTRA.max;
  return (
    <Stack
      component="form"
      noValidate
      spacing={2}
      sx={{ alignItems: 'flex-start' }}
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) onGive(count);
      }}
    >
      <Hint>{text('people.more_body', { used, limit: perDay + extraToday })}</Hint>
      <TextField
        type="number"
        size="small"
        label={text('people.more_count')}
        value={extra}
        error={!valid}
        helperText={valid ? ' ' : text('people.more_range')}
        slotProps={{ htmlInput: EXTRA }}
        onChange={(e) => {
          setExtra(e.target.value);
        }}
        sx={{ width: 220 }}
      />
      <Button type="submit" variant="contained" disabled={!valid || busy}>
        {text('people.more_confirm')}
      </Button>
    </Stack>
  );
}
