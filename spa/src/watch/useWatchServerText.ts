import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { type ServerMessage, serverMessageText } from '@/i18n/serverMessage';

/** Translates a server message code from the shared `server` namespace.
 *  Unlike the admin SPA's useServerText(), it never calls the admin API
 *  (no household time zone: the Watch API sends no timestamps in params). */
export function useWatchServerText() {
  const { t } = useTranslation('server');
  return useCallback((msg: ServerMessage) => serverMessageText(t, msg), [t]);
}
