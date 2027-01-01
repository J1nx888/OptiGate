import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import Typography from '@mui/material/Typography';

import { Hint } from './SectionCard';

interface PersonSwitchRowProps {
  name: string;
  /** Under the name: what is approved, or that nothing is checked. */
  hint: string;
  /** What doesn't work on some of their devices. */
  warning?: string;
  switchLabel: string;
  checked: boolean;
  busy: boolean;
  onSwitch: (enabled: boolean) => void;
}

/** One person's switch on an integration's People card. */
export function PersonSwitchRow(props: PersonSwitchRowProps) {
  return (
    <Stack
      direction="row"
      spacing={2}
      sx={{ alignItems: 'center', justifyContent: 'space-between' }}
    >
      <div>
        <Typography sx={{ fontWeight: 500 }}>{props.name}</Typography>
        <Hint>{props.hint}</Hint>
        {props.warning && (
          <Typography variant="body2" color="warning.main">
            {props.warning}
          </Typography>
        )}
      </div>
      <Switch
        checked={props.checked}
        disabled={props.busy}
        slotProps={{ input: { 'aria-label': props.switchLabel } }}
        onChange={(e) => {
          props.onSwitch(e.target.checked);
        }}
      />
    </Stack>
  );
}
