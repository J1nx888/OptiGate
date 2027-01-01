import { api } from './client';
import { ApiError } from './errors';

/** A file the dashboard sent, and the name it gave it. */
export interface DownloadedFile {
  blob: Blob;
  filename: string;
}

// The phone setup kit is over 100 MB and can take minutes on a slow link.
const DOWNLOAD_TIMEOUT_MS = 15 * 60_000;
// A browser that doesn't trust the dashboard's certificate refuses some
// new connections at once; another try usually gets through. A try that
// failed later (a timeout, a dropped link) isn't repeated.
const DOWNLOAD_TRIES = 3;
const REFUSED_WITHIN_MS = 10_000;
// ApiError's status when no answer came at all.
const NO_ANSWER = 0;
const PERCENT = 100;

/** GETs a file under /api/v1 through the page's own connection, telling
 *  `onPercent` how far it has got (null while the size is unknown). Only a
 *  request refused at once, with no answer, is tried again. */
export async function downloadFile(
  path: string,
  onPercent: (percent: number | null) => void,
): Promise<DownloadedFile> {
  for (let attempt = 1; ; attempt += 1) {
    const started = Date.now();
    try {
      return await downloadOnce(path, onPercent);
    } catch (error) {
      const failure = ApiError.from(error);
      const refused = failure.status === NO_ANSWER && Date.now() - started < REFUSED_WITHIN_MS;
      if (!refused || attempt >= DOWNLOAD_TRIES) throw failure;
    }
  }
}

async function downloadOnce(
  path: string,
  onPercent: (percent: number | null) => void,
): Promise<DownloadedFile> {
  const response = await api.get<Blob>(path, {
    responseType: 'blob',
    timeout: DOWNLOAD_TIMEOUT_MS,
    onDownloadProgress: ({ loaded, total }) => {
      onPercent(total ? Math.floor((loaded * PERCENT) / total) : null);
    },
  });
  const disposition = String(response.headers['content-disposition'] ?? '');
  const name = /filename="?([\w.-]+)"?/.exec(disposition)?.[1];
  return { blob: response.data, filename: name ?? path.split('/').pop() ?? 'download' };
}

// Long enough for the click to have started the download.
const REVOKE_AFTER_MS = 1000;

/** Hands a finished download to the browser. */
export function saveFile({ blob, filename }: DownloadedFile) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, REVOKE_AFTER_MS);
}
