import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

export interface ServerMessage {
  code: string;
  text?: string;
  message?: string; // ApiError carries the English text as `message`
  params?: Record<string, string | number>;
  /** A second sentence the server attached (step 14: "takes effect…"). */
  followup?: ServerMessage;
}

type LooseT = (key: string, options: Record<string, unknown>) => string;

const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

/** Translates a server `code` (server namespace), falling back to the
 *  server's English text when there's no key for it. */
export function useServerText() {
  const { t } = useTranslation('server');
  const zone = useHouseholdZone();
  return useCallback(
    function translate(msg: ServerMessage): string {
      // A param named *_at holding a UTC timestamp is shown in the
      // household zone ("…until 2026-09-29 16:00 EDT").
      const params = Object.fromEntries(
        Object.entries(msg.params ?? {}).map(([key, value]) =>
          key.endsWith('_at') && typeof value === 'string' && ISO_UTC.test(value)
            ? [key, formatTimestamp(value, zone)]
            : [key, value],
        ),
      );
      const main = (t as unknown as LooseT)(msg.code, {
        ...params,
        // Server fallback text may carry a leading space meant for the
        // legacy concatenation; trim it here.
        defaultValue: (msg.text ?? msg.message ?? msg.code).trim(),
      });
      return msg.followup ? `${main} ${translate(msg.followup)}` : main;
    },
    [t, zone],
  );
}
