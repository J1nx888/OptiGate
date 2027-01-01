/** The small part of Twitch's embed script the Watch page uses, a loader
 *  for OptiGate's copy of it (/watch/api/v1/twitch/player.js, served by
 *  integrations/twitch/player_script.py), and Twitch's implementation of
 *  the Watch player (watch/player.ts).
 *
 *  The channel, or the past broadcast (internal #332), is fixed when the player
 *  is made. The page never calls setChannel, setVideo or setCollection,
 *  and its player can't be switched back: runPlayer closes it instead
 *  (design "Channel changes inside the player"). */

import type { PlayerKind, PlayerState, WatchPlayer } from '@/watch/player';

export interface TwitchPlayerOptions {
  /** A live channel's login name, or */
  channel?: string;
  /** one past broadcast's id (digits). */
  video?: string;
  parent: string[];
  width: string;
  height: string;
  autoplay: boolean;
}

export interface TwitchPlayerInstance {
  /** The channel's login name the player is on now ('' before it knows). */
  getChannel(): string;
  /** The past broadcast's id it is on now ('' when none); Twitch's script
   *  may put a 'v' in front. */
  getVideo(): string;
  getCurrentTime(): number;
  addEventListener(event: string, callback: () => void): void;
  destroy(): void;
}

export interface TwitchNamespace {
  Player: new (element: HTMLElement, options: TwitchPlayerOptions) => TwitchPlayerInstance;
}

declare global {
  interface Window {
    Twitch?: Partial<TwitchNamespace>;
  }
}

export const PLAYER_SCRIPT = '/watch/api/v1/twitch/player.js';

/** The player's events (Twitch.Player.READY and so on); each is a moment
 *  to check the channel. */
const EVENTS: Record<string, PlayerState> = {
  ready: 'other',
  play: 'other',
  playing: 'playing',
  pause: 'paused',
  ended: 'ended',
};

let loading: Promise<TwitchNamespace> | null = null;

function ready(): TwitchNamespace | null {
  const twitch = window.Twitch;
  return twitch?.Player ? { Player: twitch.Player } : null;
}

/** Loads the embed script once. A failed load can be retried. */
export function loadTwitchScript(): Promise<TwitchNamespace> {
  const already = ready();
  if (already) return Promise.resolve(already);
  loading ??= new Promise<TwitchNamespace>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = PLAYER_SCRIPT;
    script.async = true;
    script.onload = () => {
      const api = ready();
      if (api) {
        resolve(api);
      } else {
        loading = null;
        reject(new Error('Twitch player script loaded without a Player'));
      }
    };
    script.onerror = () => {
      loading = null;
      script.remove();
      reject(new Error('Twitch player script failed to load'));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** For tests only. */
export function resetTwitchScriptForTests(): void {
  loading = null;
}

function adapt(player: TwitchPlayerInstance, shownId: () => string): WatchPlayer {
  return {
    shownId,
    currentTime: () => player.getCurrentTime(),
    show: () => {
      // Never: the page doesn't change a Twitch player's channel.
    },
    destroy: () => {
      player.destroy();
    },
  };
}

type Target = 'channel' | 'video';

/** What the player is on now, named as `item.id` names it. */
const SHOWN: Record<Target, (player: TwitchPlayerInstance) => string> = {
  // Login names are lower case; the player keeps what it was given.
  channel: (player) => player.getChannel().toLowerCase(),
  video: (player) => player.getVideo().replace(/^v/, ''),
};

/** Twitch's interactive player for one `target`, named by `item.id`.
 *  `parent` is the Watch page's own host, which Twitch requires (design
 *  "The Watch page's address"). */
function playerFor(target: Target): PlayerKind {
  return {
    load: async () => {
      await loadTwitchScript();
    },
    create: (mount, item, callbacks) => {
      const Twitch = ready();
      if (!Twitch) throw new Error('Twitch player script is not loaded');
      const player = new Twitch.Player(mount, {
        [target]: item.id,
        parent: [window.location.hostname],
        width: '100%',
        height: '100%',
        autoplay: true,
      });
      const watched = adapt(player, () => SHOWN[target](player));
      for (const [event, state] of Object.entries(EVENTS)) {
        player.addEventListener(event, () => {
          callbacks.onState(watched, state);
        });
      }
      return watched;
    },
  };
}

/** One live channel; `item.id` is its login name. */
export const twitchPlayer = playerFor('channel');

/** One past broadcast; `item.id` is its video id. */
export const twitchBroadcastPlayer = playerFor('video');
