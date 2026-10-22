/** The small part of YouTube's IFrame Player API the Watch app uses, and
 *  a loader for OptiGate's copy of it (/watch/yt/iframe_api.js, which
 *  dashboard/services/youtube_assets.py serves). */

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
    window.onYouTubeIframeAPIReady = () => {
      previous?.();
      const api = ready();
      if (api) resolve(api);
      else reject(new Error('YouTube player script loaded without a Player'));
    };
    const script = document.createElement('script');
    script.src = API_SCRIPT;
    script.async = true;
    script.onerror = () => {
      loading = null;
      reject(new Error('YouTube player script failed to load'));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** For tests only. */
export function resetYouTubeApiForTests(): void {
  loading = null;
}
