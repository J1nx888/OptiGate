import FormControlLabel from '@mui/material/FormControlLabel';
import Switch from '@mui/material/Switch';
import type { ReactNode } from 'react';

import { Hint } from '@/components/SectionCard';
import { ChangeRow } from '@/components/rows/ChangeRow';

/** A setting that is on or off: how it is now, and behind Change the switch
 *  with what it does. */
export function SwitchRow({
  title,
  state,
  label,
  on,
  busy,
  onSwitch,
  children,
}: {
  title: string;
  state: string;
  label: string;
  on: boolean;
  busy: boolean;
  onSwitch: (on: boolean) => void;
  /** What it does. */
  children: ReactNode;
}) {
  return (
    <ChangeRow title={title} state={state}>
      <FormControlLabel
        label={label}
        control={
          <Switch
            checked={on}
            disabled={busy}
            onChange={(_e, next) => {
              onSwitch(next);
            }}
          />
        }
      />
      <Hint component="div">{children}</Hint>
    </ChangeRow>
  );
}
