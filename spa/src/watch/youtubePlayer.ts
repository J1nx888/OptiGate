/** The small part of YouTube's IFrame Player API the Watch app uses, a
 *  loader for OptiGate's copy of it (/watch/yt/iframe_api.js, which
 *  dashboard/services/youtube_assets.py serves), and YouTube's
 *  implementation of the Watch player (player.ts). */

import type { PlayerKind, PlayerState, WatchPlayer } from './player';

export interface YTVideoData {
  video_id: string;
  title?: string;
}

export interface YTPlayer {
  getVideoData(): YTVideoData;
  getCurrentTime(): number;
  loadVideoById(videoId: string): void;
  destroy(): void;
}

export interface YTPlayerEvent {
  target: YTPlayer;
}

export interface YTStateChangeEvent extends YTPlayerEvent {
  data: number;
}

export interface YTPlayerOptions {
  host: string;
  videoId: string;
  width: string;
  height: string;
  playerVars: Record<string, string | number>;
  events: {
    onReady?: (event: YTPlayerEvent) => void;
    onStateChange?: (event: YTStateChangeEvent) => void;
    onError?: (event: YTStateChangeEvent) => void;
  };
}

export interface YTNamespace {
  Player: new (element: HTMLElement, options: YTPlayerOptions) => YTPlayer;
}

declare global {
  interface Window {
    YT?: Partial<YTNamespace>;
    onYouTubeIframeAPIReady?: () => void;
  }
}

/** YT.PlayerState values (stable public constants). */
export const PLAYER_STATE = { ENDED: 0, PLAYING: 1, PAUSED: 2 } as const;

export const EMBED_HOST = 'https://www.youtube-nocookie.com';
export const API_SCRIPT = '/watch/yt/iframe_api.js';

let loading: Promise<YTNamespace> | null = null;

function ready(): YTNamespace | null {
  const yt = window.YT;
  return yt?.Player ? { Player: yt.Player } : null;
}

/** Loads the IFrame API once; resolves when YouTube calls
 *  onYouTubeIframeAPIReady. A failed load can be retried. */
export function loadYouTubeApi(): Promise<YTNamespace> {
  const already = ready();
  if (already) return Promise.resolve(already);
  loading ??= new Promise<YTNamespace>((resolve, reject) => {
    const previous = window.onYouTubeIframeAPIReady;
    const script = document.createElement('script');
    // Either failure forgets this attempt, so the next play loads the script
    // again; a rejected promise used to stay cached (internal #463).
    const fail = (message: string) => {
      loading = null;
      window.onYouTubeIframeAPIReady = previous;
      script.remove();
      reject(new Error(message));
    };
    window.onYouTubeIframeAPIReady = () => {
      previous?.();
      const api = ready();
      if (api) resolve(api);
      else fail('YouTube player script loaded without a Player');
    };
    script.src = API_SCRIPT;
    script.async = true;
    script.onerror = () => {
      fail('YouTube player script failed to load');
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** For tests only. */
export function resetYouTubeApiForTests(): void {
  loading = null;
}

const STATES: Record<number, PlayerState | undefined> = {
  [PLAYER_STATE.PLAYING]: 'playing',
  [PLAYER_STATE.PAUSED]: 'paused',
  [PLAYER_STATE.ENDED]: 'ended',
};

function adapt(player: YTPlayer): WatchPlayer {
  return {
    shownId: () => player.getVideoData().video_id,
    currentTime: () => player.getCurrentTime(),
    show: (id) => {
      player.loadVideoById(id);
    },
    destroy: () => {
      player.destroy();
    },
  };
}

/** YouTube's embedded player from the nocookie host, without related
 *  videos from other channels. */
export const youtubePlayer: PlayerKind = {
  load: async () => {
    await loadYouTubeApi();
  },
  create: (mount, item, callbacks) => {
    const YT = ready();
    if (!YT) throw new Error('YouTube player script is not loaded');
    return adapt(
      new YT.Player(mount, {
        host: EMBED_HOST,
        videoId: item.id,
        width: '100%',
        height: '100%',
        playerVars: {
          rel: 0,
          playsinline: 1,
          enablejsapi: 1,
          origin: window.location.origin,
          ...(item.start > 0 ? { start: item.start } : {}),
        },
        events: {
          onStateChange: (event) => {
            callbacks.onState(adapt(event.target), STATES[event.data] ?? 'other');
          },
          onError: callbacks.onError,
        },
      }),
    );
  },
};
