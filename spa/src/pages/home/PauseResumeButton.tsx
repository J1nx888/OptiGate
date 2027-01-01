import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

/** Pauses the internet for a child, a device or a group, or resumes it.
 *  `primary`: the page's main button, which says whose. `internetOnly`: a
 *  phone that also has a pause for its apps, so the button says which. */
export function PauseResumeButton({
  name,
  paused,
  busy,
  onPause,
  onResume,
  primary = false,
  internetOnly = false,
}: {
  name: string;
  paused: boolean;
  busy: boolean;
  onPause: () => void;
  onResume: () => void;
  primary?: boolean;
  internetOnly?: boolean;
}) {
  const { t } = useTranslation('home');
  const words = (action: 'pause' | 'resume') => {
    const full = t(`children.${action}${internetOnly ? '_internet' : ''}_aria`, { name });
    if (internetOnly) return { full, label: t(`children.${action}_internet`) };
    return { full, label: primary ? full : t(`children.${action}`) };
  };
  const { full, label } = words(paused ? 'resume' : 'pause');
  return paused ? (
    <Button size="small" variant="contained" aria-label={full} disabled={busy} onClick={onResume}>
      {label}
    </Button>
  ) : (
    <Button
      size="small"
      {...(primary ? { variant: 'contained' } : { variant: 'outlined', color: 'error' })}
      aria-label={full}
      disabled={busy}
      onClick={onPause}
    >
      {label}
    </Button>
  );
}
