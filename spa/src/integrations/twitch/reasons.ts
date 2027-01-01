import type { IntegrationText } from '@/integrations/text';

import type { TwitchWatchBroadcast, TwitchWatchChannel } from './watchApi';

const KNOWN = new Set([
  'tw_not_live',
  'tw_state_unknown',
  'tw_category_blocked',
  'tw_label_refused',
  'tw_blocked_by_parent',
  'tw_blocked_now',
  'tw_not_approved',
  'tw_not_managed',
]);

/** Why a channel can't play, in the kid's words. */
export function reasonText(t: IntegrationText, channel: TwitchWatchChannel): string {
  const reason = channel.reason ?? 'other';
  return t(`watch.reason.${KNOWN.has(reason) ? reason : 'other'}`, {
    name: channel.display_name,
    category: channel.category ?? '',
    labels: channel.labels.join(', '),
  });
}

const BROADCAST = new Set(['tw_broadcast_not_approved', 'tw_broadcast_gone']);
// The channel's own refusals that apply to its past broadcasts too.
const CHANNEL = new Set([
  'tw_blocked_by_parent',
  'tw_blocked_now',
  'tw_not_approved',
  'tw_not_managed',
]);

/** Why a past broadcast of `channelName` can't play, in the kid's words. */
export function broadcastReasonText(
  t: IntegrationText,
  broadcast: TwitchWatchBroadcast,
  channelName: string,
): string {
  const reason = broadcast.reason ?? 'other';
  if (BROADCAST.has(reason)) return t(`watch.broadcasts.reason.${reason}`);
  if (CHANNEL.has(reason)) return t(`watch.reason.${reason}`, { name: channelName });
  return t('watch.broadcasts.reason.other');
}
