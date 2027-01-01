import type { TwitchLabel } from './api';

/** Label ids by Twitch's full names, joined for a sentence. An id Twitch
 *  no longer lists shows as itself. */
export function labelNames(ids: readonly string[], labels: readonly TwitchLabel[]): string {
  const names = new Map(labels.map((l) => [l.id, l.name]));
  return ids.map((id) => names.get(id) ?? id).join(', ');
}
