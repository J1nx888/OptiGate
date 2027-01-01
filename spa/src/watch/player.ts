/** The player interface every Watch section's embedded player implements
 *  (YouTube's is youtubePlayer.ts), and the one way a player is run: it
 *  reports what plays, and switches back if it ever shows something else,
 *  or closes, for a service whose player can't be trusted to switch back
 *  (design doc: "the Watch page watches its own player"). */

/** The states the Watch page reacts to; anything else is 'other'. */
export type PlayerState = 'playing' | 'paused' | 'ended' | 'other';

export interface WatchPlayer {
  /** What the player is showing now, as the service names it ('' or
   *  null when it can't say yet). */
  shownId(): string | null;
  /** Seconds into what is playing. */
  currentTime(): number;
  /** Switch the player (back) to this item. */
  show(id: string): void;
  destroy(): void;
}

export interface PlayerCallbacks {
  onState: (player: WatchPlayer, state: PlayerState) => void;
  onError: () => void;
}

export interface PlayerItem {
  id: string;
  /** Seconds to start at; 0 = from the start. */
  start: number;
}

export interface PlayerKind {
  /** Loads the service's player script once; rejects when it can't. */
  load(): Promise<void>;
  /** Makes a player in `mount`, once load() has resolved. */
  create(mount: HTMLElement, item: PlayerItem, callbacks: PlayerCallbacks): WatchPlayer;
}

export type PlayerEvent = 'play' | 'pause' | 'end' | 'progress' | 'unapproved';

export type ReportPlay = (id: string, event: PlayerEvent, position: number | null) => void;

export const PROGRESS_MS = 30_000;

export interface RunOptions {
  /** Close the player instead of switching it back: anything else shown,
   *  or nothing once it has played (before that its script may not know
   *  yet), takes the player away and then calls this. For a service whose
   *  player can change what it shows by itself. */
  onClosed?: () => void;
  /** Take the player away when what it plays ends, then call this: for a
   *  player that goes on to something else by itself afterwards. */
  onEnded?: () => void;
}

/** runPlayer()'s result: call it to clean up. */
export interface PlayerRun {
  (): void;
  /** Check what the player shows now, as on a state change (for a page
   *  that also checks on a timer). Nothing before the first state. */
  check: () => void;
}

/** Runs one item in a player made in `mount`: reports play, pause, end and
 *  progress every PROGRESS_MS while playing, a pause when the page is
 *  hidden or the player closed while playing, and anything else shown as
 *  'unapproved' ('' when it shows nothing) before switching back, or
 *  closing with `options.onClosed`. Returns the clean-up. */
export function runPlayer(
  kind: PlayerKind,
  mount: HTMLElement,
  item: PlayerItem,
  report: ReportPlay,
  onFailed: () => void,
  options: RunOptions = {},
): PlayerRun {
  let player: WatchPlayer | null = null;
  let playing = false;
  let progress: number | undefined;
  let cancelled = false;
  let started = false;
  let played = false;
  let closed = false;

  const send = (event: PlayerEvent) => {
    report(item.id, event, player ? player.currentTime() : null);
  };
  const stopProgress = () => {
    window.clearInterval(progress);
    progress = undefined;
  };
  const onPageHide = () => {
    if (playing) send('pause');
  };
  /** Takes the player away for good. */
  const close = (shown: WatchPlayer) => {
    closed = true;
    playing = false;
    stopProgress();
    (player ?? shown).destroy();
    player = null;
  };
  /** Whether `shown` shows the item; reports and corrects it when not. */
  const verify = (shown: WatchPlayer): boolean => {
    const id = shown.shownId();
    if (id === item.id || (!id && !(options.onClosed && played))) return true;
    report(id ?? '', 'unapproved', null);
    if (options.onClosed) {
      close(shown);
      options.onClosed();
    } else {
      shown.show(item.id);
    }
    return false;
  };

  const callbacks: PlayerCallbacks = {
    onState: (shown, state) => {
      if (closed) return;
      started = true;
      if (state === 'playing') played = true;
      if (!verify(shown)) return;
      if (state === 'playing') {
        playing = true;
        send('play');
        stopProgress();
        progress = window.setInterval(() => {
          send('progress');
        }, PROGRESS_MS);
      } else if (state === 'paused' || state === 'ended') {
        playing = false;
        stopProgress();
        send(state === 'ended' ? 'end' : 'pause');
        if (state === 'ended' && options.onEnded) {
          close(shown);
          options.onEnded();
        }
      }
    },
    onError: onFailed,
  };

  kind.load().then(
    () => {
      if (!cancelled) player = kind.create(mount, item, callbacks);
    },
    () => {
      if (!cancelled) onFailed();
    },
  );
  window.addEventListener('pagehide', onPageHide);

  const stop = () => {
    cancelled = true;
    window.removeEventListener('pagehide', onPageHide);
    stopProgress();
    if (playing) send('pause');
    player?.destroy();
  };
  return Object.assign(stop, {
    check: () => {
      if (player && started && !closed) verify(player);
    },
  });
}
