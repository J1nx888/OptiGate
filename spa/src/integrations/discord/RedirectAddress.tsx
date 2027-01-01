import { faCheck, faCopy } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import IconButton from '@mui/material/IconButton';
import Stack from '@mui/material/Stack';
import Tooltip from '@mui/material/Tooltip';
import { useState } from 'react';

import { Hint } from '@/components/SectionCard';

import { useDiscordText } from './text';

/** What to enter at Discord so a child's connect comes back here. */
export function RedirectAddress({ address }: { address: string }) {
  const t = useDiscordText();
  const [copied, setCopied] = useState(false);
  const label = copied ? t('setup.copied') : t('setup.copy');
  return (
    <Stack spacing={0.5}>
      <Hint>{t('setup.redirect')}</Hint>
      <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', minWidth: 0 }}>
        <code style={{ overflowWrap: 'anywhere' }}>{address}</code>
        <Tooltip title={label}>
          <IconButton
            size="small"
            aria-label={label}
            onClick={() => {
              void navigator.clipboard.writeText(address).then(() => {
                setCopied(true);
              });
            }}
          >
            <FontAwesomeIcon icon={copied ? faCheck : faCopy} />
          </IconButton>
        </Tooltip>
      </Stack>
    </Stack>
  );
}
