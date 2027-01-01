import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';

import type { TwitchLabel } from './api';

/** Twitch's labels by their full names, each with a tick box. */
export function LabelTicks({
  labels,
  ticked,
  onChange,
  always,
}: {
  labels: TwitchLabel[];
  ticked: ReadonlySet<string>;
  onChange: (ticked: ReadonlySet<string>) => void;
  /** Labels that can't be unticked here, and the words that say so. */
  always?: { ids: string[]; text: (label: string) => string };
}) {
  return (
    <Stack>
      {labels.map(({ id, name }) => {
        const fixed = always?.ids.includes(id) ?? false;
        return (
          <FormControlLabel
            key={id}
            label={fixed && always ? always.text(name) : name}
            control={
              <Checkbox
                size="small"
                checked={fixed || ticked.has(id)}
                disabled={fixed}
                onChange={(e) => {
                  const next = new Set(ticked);
                  if (e.target.checked) next.add(id);
                  else next.delete(id);
                  onChange(next);
                }}
              />
            }
          />
        );
      })}
    </Stack>
  );
}
