import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { looseT } from '@/i18n/looseT';

interface ServerMessage {
  code: string;
  text?: string;
  message?: string;
  params?: Record<string, string | number>;
}

/** Translates a server message code from the shared `server` namespace.
 *  Unlike the admin SPA's useServerText(), it never calls the admin API
 *  (no household time zone: the Watch API sends no timestamps in params). */
export function useWatchServerText() {
  const { t } = useTranslation('server');
  return useCallback(
    (msg: ServerMessage) =>
      looseT(t, msg.code, (msg.text ?? msg.message ?? msg.code).trim(), msg.params ?? {}),
    [t],
  );
}
