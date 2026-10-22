import { faDownload } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';

/** A plain link to a CSV/ZIP API endpoint; the browser sends the session
 *  cookie and saves the file. `href` is the path under /api/v1. */
export function DownloadButton({ href, label }: { href: string; label: string }) {
  return (
    <Button
      size="small"
      href={`/api/v1${href}`}
      download
      startIcon={<FontAwesomeIcon icon={faDownload} />}
    >
      {label}
    </Button>
  );
}
