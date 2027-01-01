import Button, { type ButtonProps } from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';

type BusyButtonProps = ButtonProps & {
  /** The action is running: spinner, `busyLabel`, disabled. */
  busy: boolean;
  busyLabel: string;
};

/** A button for an action that can take a while (a big category's first
 *  download or delete): while it runs it shows a spinner and says what it
 *  is doing, like "Sync now" always has, instead of looking stuck. */
export function BusyButton({
  busy,
  busyLabel,
  children,
  disabled,
  startIcon,
  ...rest
}: BusyButtonProps) {
  return (
    <Button
      {...rest}
      disabled={busy || disabled}
      aria-busy={busy || undefined}
      startIcon={busy ? <CircularProgress size={14} color="inherit" aria-hidden /> : startIcon}
    >
      {busy ? busyLabel : children}
    </Button>
  );
}
