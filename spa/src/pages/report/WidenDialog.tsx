import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Typography from '@mui/material/Typography';
import { Trans, useTranslation } from 'react-i18next';

import type { WidenOffer } from './useApprove';

/** The classic "Allow all of <parent>?" page, as a dialog (D18-2). */
export function WidenDialog({
  widen,
  busy,
  onClose,
  onConfirm,
}: {
  widen: WidenOffer;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const { t } = useTranslation('report');
  const { offer } = widen;
  const label = offer.label_kind === 'everyone' ? t('widen.everyone') : offer.label;
  return (
    <Dialog open onClose={onClose} aria-labelledby="widen-title">
      <DialogTitle id="widen-title">{t('widen.title', { host: offer.host })}</DialogTitle>
      <DialogContent>
        <Typography>
          <Trans
            t={t}
            i18nKey={offer.categories.length ? 'widen.body_categories' : 'widen.body'}
            values={{
              host: offer.host,
              parent: offer.parent,
              categories: offer.categories.join(', '),
              label,
            }}
            components={{ strong: <strong /> }}
          />
        </Typography>
      </DialogContent>
      <DialogActions sx={{ flexWrap: 'wrap', gap: 1 }}>
        <Button onClick={onClose}>{t('widen.cancel')}</Button>
        <Button variant="contained" disabled={busy} onClick={onConfirm}>
          {t('widen.confirm', { parent: offer.parent, label })}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
