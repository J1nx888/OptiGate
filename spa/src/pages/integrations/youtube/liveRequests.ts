import type { YouTubeRequest } from '@/api/endpoints/youtube';

/** How a parent answers a live request (internal #310): this one stream, or all
 *  live streams from the channel, for the asker or everyone who has it. */
export interface LiveChoice {
  what: 'stream' | 'channel';
  who: 'asker' | 'everyone';
}

/** The choice values, as the radio and select options carry them. */
export const WHAT = { stream: 'stream', channel: 'channel' } as const;
export const WHO = { asker: 'asker', everyone: 'everyone' } as const;

/** A request for a stream on air or coming up, or for a channel's live streams. */
export function isLiveRequest(r: YouTubeRequest): boolean {
  return r.kind === 'live' || r.live_state !== null;
}

/** What the answer starts as: one stream when it was a stream, for the asker. */
export function defaultLiveChoice(r: YouTubeRequest): LiveChoice {
  return { what: r.kind === 'live' ? WHAT.channel : WHAT.stream, who: WHO.asker };
}
