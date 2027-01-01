import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { type ServerMessage, serverMessageText } from './serverMessage';

export type { ServerMessage } from './serverMessage';

const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

/** Translates a server `code` (server namespace), falling back to the
 *  server's English text when there's no key for it. */
export function useServerText() {
  const { t } = useTranslation('server');
  const zone = useHouseholdZone();
  return useCallback(
    (msg: ServerMessage): string =>
      // A param named *_at holding a UTC timestamp is shown in the
      // household zone ("…until 2026-09-29 16:00 EDT").
      serverMessageText(t, msg, (key, value) =>
        key.endsWith('_at') && typeof value === 'string' && ISO_UTC.test(value)
          ? formatTimestamp(value, zone)
          : value,
      ),
    [t, zone],
  );
}
