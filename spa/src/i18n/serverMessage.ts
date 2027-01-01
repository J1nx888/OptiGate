import type { TFunction } from 'i18next';

import { looseT } from './looseT';

export interface ServerMessage {
  code: string;
  text?: string;
  message?: string; // ApiError carries the English text as `message`
  params?: Record<string, string | number>;
  /** A second sentence the server attached (step 14: "takes effect…"). */
  followup?: ServerMessage;
}

/** Shows one param's value; the admin SPA puts timestamps in the household zone. */
export type ParamFormat = (key: string, value: string | number) => string | number;

const asSent: ParamFormat = (_key, value) => value;

/** A server message's text: its `code` in the server namespace, else the
 *  English the server sent, then any followup. Shared by the admin SPA's
 *  useServerText() and the Kids and Watch pages' useWatchServerText(),
 *  which can't call the admin API for the household zone. */
export function serverMessageText(
  t: TFunction<'server'>,
  msg: ServerMessage,
  formatParam: ParamFormat = asSent,
): string {
  const params = Object.fromEntries(
    Object.entries(msg.params ?? {}).map(([key, value]) => [key, formatParam(key, value)]),
  );
  // Server fallback text may carry a leading space meant for the legacy
  // concatenation; trim it here.
  const main = looseT(t, msg.code, (msg.text ?? msg.message ?? msg.code).trim(), params);
  return msg.followup ? `${main} ${serverMessageText(t, msg.followup, formatParam)}` : main;
}
