import Alert from '@mui/material/Alert';
import Snackbar from '@mui/material/Snackbar';

import { useServerText } from '@/i18n/useServerText';
import { useNoticeStore } from '@/stores/noticeStore';

import { STICKY_BOTTOM } from './scrollClearance';

const SEVERITY = { success: 'success', warning: 'warning', error: 'error' } as const;

/** Shows queued notices one at a time. Errors stay until dismissed (the
 *  legacy red flash stayed on the page); successes close after 6 s, or at the
 *  next tap: on a phone they would cover a menu it opens. */
export function Notifier() {
  const serverText = useServerText();
  const current = useNoticeStore((s) => s.queue[0]);
  const dismiss = useNoticeStore((s) => s.dismiss);
  if (!current) return null;
  const close = () => {
    dismiss(current.id);
  };
  return (
    <Snackbar
      key={current.id}
      open
      onClose={(_event, reason) => {
        if (reason !== 'clickaway' || current.level === 'success') close();
      }}
      autoHideDuration={current.level === 'error' ? null : 6000}
      anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      sx={{ mb: STICKY_BOTTOM }}
    >
      <Alert
        severity={SEVERITY[current.level]}
        onClose={close}
        variant="filled"
        sx={{ maxWidth: 640 }}
      >
        {serverText(current)}
      </Alert>
    </Snackbar>
  );
}
