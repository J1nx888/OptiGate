import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import { useTranslation } from 'react-i18next';

import { useConfirmStore } from '@/stores/confirmStore';

export function ConfirmDialog() {
  const { t } = useTranslation();
  const request = useConfirmStore((s) => s.request);
  const close = useConfirmStore((s) => s.close);
  return (
    <Dialog
      open={Boolean(request)}
      onClose={() => {
        close(false);
      }}
      aria-labelledby="confirm-title"
    >
      {request && (
        <>
          <DialogTitle id="confirm-title">{request.title}</DialogTitle>
          {/* Focusable, so the arrow keys scroll a long one on a small screen. */}
          <DialogContent tabIndex={0} role="group" aria-labelledby="confirm-title">
            <DialogContentText>{request.body}</DialogContentText>
            {request.points && request.points.length > 0 && (
              <DialogContentText component="ul" sx={{ mt: 1, mb: 0, pl: 3, '& li': { mb: 0.75 } }}>
                {request.points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </DialogContentText>
            )}
          </DialogContent>
          <DialogActions>
            {/* The dialog itself takes the focus, not a button: Enter never
                confirms by accident, and Escape or a click outside cancels. */}
            <Button
              onClick={() => {
                close(false);
              }}
            >
              {request.cancelLabel ?? t('actions.cancel')}
            </Button>
            <Button
              variant="contained"
              color={request.destructive ? 'error' : 'primary'}
              onClick={() => {
                close(true);
              }}
            >
              {request.confirmLabel}
            </Button>
          </DialogActions>
        </>
      )}
    </Dialog>
  );
}
