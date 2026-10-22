import { faCheck, faCopy } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import IconButton from '@mui/material/IconButton';
import Stack from '@mui/material/Stack';
import Tooltip from '@mui/material/Tooltip';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

/** A host command (never translated) with a copy button (deliberate
 *  change D11-2: these are meant to be pasted into an SSH session). */
export function CommandLine({ command }: { command: string }) {
  const { t } = useTranslation('health');
  const [copied, setCopied] = useState(false);
  const label = copied ? t('toggle.copied') : t('toggle.copy');
  return (
    <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', minWidth: 0 }}>
      <code style={{ overflowWrap: 'anywhere' }}>{command}</code>
      <Tooltip title={label}>
        <IconButton
          size="small"
          aria-label={label}
          onClick={() => {
            void navigator.clipboard.writeText(command).then(() => {
              setCopied(true);
            });
          }}
        >
          <FontAwesomeIcon icon={copied ? faCheck : faCopy} />
        </IconButton>
      </Tooltip>
    </Stack>
  );
}
