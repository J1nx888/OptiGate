import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { IssuedConfig } from '@/api/endpoints/awayFromHome';

const QR_SIZE = 240;

/** What a VPN setup dialog needs from the box's answer. */
interface IssuedVpn {
  config: string;
  /** The configuration as a QR code, an SVG data URI. */
  qr: string;
}

/** A VPN setup, shown once: the QR code, the steps, a warning, and the
 *  configuration's text on request. The caller drops `issued` on close, so
 *  the private key is gone from the page. */
export function VpnQrDialog({
  title,
  alt,
  steps,
  warning,
  issued,
  onClose,
}: {
  title: string;
  alt: string;
  steps: string[];
  warning: string;
  issued: IssuedVpn;
  onClose: () => void;
}) {
  const { t } = useTranslation('away');
  const titleId = useId();
  const [showText, setShowText] = useState(false);
  return (
    <Dialog open onClose={onClose} aria-labelledby={titleId} fullWidth maxWidth="sm">
      <DialogTitle id={titleId}>{title}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          <Box sx={{ display: 'flex', justifyContent: 'center' }}>
            <img src={issued.qr} alt={alt} width={QR_SIZE} height={QR_SIZE} />
          </Box>
          <Box component="ol" sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
            {steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </Box>
          <Alert severity="info">{t('qr.one_vpn')}</Alert>
          <Alert severity="warning">{warning}</Alert>
          {showText ? (
            <TextField
              label={t('qr.text_label')}
              value={issued.config}
              multiline
              fullWidth
              slotProps={{ input: { readOnly: true, sx: { fontFamily: 'monospace' } } }}
            />
          ) : (
            <Box>
              <Button
                onClick={() => {
                  setShowText(true);
                }}
              >
                {t('qr.show_text')}
              </Button>
            </Box>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button variant="contained" onClick={onClose}>
          {t('qr.done')}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

/** A device's VPN setup (internal #214). */
export function QrDialog({
  name,
  issued,
  onClose,
}: {
  name: string;
  issued: IssuedConfig;
  onClose: () => void;
}) {
  const { t } = useTranslation('away');
  return (
    <VpnQrDialog
      title={t('qr.title', { name })}
      alt={t('qr.alt')}
      steps={[
        t('qr.step_import'),
        t('qr.step_always_on'),
        t('qr.step_lockdown'),
        t('qr.step_battery'),
        t('qr.step_data'),
        t('qr.step_mac'),
      ]}
      warning={t('qr.warning')}
      issued={issued}
      onClose={onClose}
    />
  );
}
