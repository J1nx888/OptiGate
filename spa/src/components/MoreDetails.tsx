import Collapse from '@mui/material/Collapse';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { type ReactNode, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

/** The long technical explanation behind a "More details" link, so a page
 *  reads as a short summary first (Settings and Health revamp, 2026-10-02). */
export function MoreDetails({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div>
      <Link
        component="button"
        type="button"
        variant="body2"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOpen(!open);
        }}
      >
        {open ? t('details.less') : t('details.more')}
      </Link>
      <Collapse in={open} id={id}>
        <Stack spacing={1} sx={{ mt: 1 }}>
          {children}
        </Stack>
      </Collapse>
    </div>
  );
}
