import { faDownload } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { type MouseEvent, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { API_BASE } from '@/api/client';
import { downloadFile, saveFile } from '@/api/download';

/** Downloads a CSV/ZIP from the API. The page fetches it itself and saves
 *  it, rather than leaving it to the browser's download manager: a browser
 *  that doesn't trust the dashboard's certificate refuses the download
 *  manager's new connection, while the page's own requests get through (the
 *  phone setup rehearsal, 2026-12-09). It stays a link to the file, for a
 *  click that doesn't reach the script. `href` is the path under /api/v1. */
export function DownloadButton({ href, label }: { href: string; label: string }) {
  const { t } = useTranslation('common');
  const [busy, setBusy] = useState(false);
  const [percent, setPercent] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  // A second click before the page redraws still sees busy as false.
  const running = useRef(false);

  const start = async (event: MouseEvent) => {
    event.preventDefault();
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setFailed(false);
    setPercent(null);
    try {
      saveFile(await downloadFile(href, setPercent));
    } catch {
      setFailed(true);
    } finally {
      running.current = false;
      setBusy(false);
    }
  };

  let shown = label;
  if (busy) {
    shown = percent === null ? t('download.starting') : t('download.percent', { percent });
  }

  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
      <Button
        size="small"
        href={`${API_BASE}${href}`}
        download
        aria-busy={busy}
        onClick={(event) => void start(event)}
        startIcon={<FontAwesomeIcon icon={faDownload} />}
      >
        {shown}
      </Button>
      {failed && (
        <Typography variant="body2" color="error" role="alert">
          {t('download.failed')}
        </Typography>
      )}
    </Stack>
  );
}
