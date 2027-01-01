import { afterEach, describe, expect, it, vi } from 'vitest';

import type { PlayerCallbacks } from '@/watch/player';

import {
  loadTwitchScript,
  PLAYER_SCRIPT,
  resetTwitchScriptForTests,
  type TwitchNamespace,
  type TwitchPlayerOptions,
  twitchBroadcastPlayer,
  twitchPlayer,
} from './twitchPlayer';

const scripts = () =>
  document.head.querySelectorAll<HTMLScriptElement>(`script[src="${PLAYER_SCRIPT}"]`);

afterEach(() => {
  resetTwitchScriptForTests();
  delete window.Twitch;
  scripts().forEach((script) => {
    script.remove();
  });
});

// Stands in for Twitch.Player: what the embed script would set up.
const made: { options?: TwitchPlayerOptions; listeners: Record<string, () => void> } = {
  listeners: {},
};
let channel = '';
let video = '';
const destroy = vi.fn();

class FakePlayer {
  constructor(_el: HTMLElement, options: TwitchPlayerOptions) {
    made.options = options;
    made.listeners = {};
    channel = options.channel ?? '';
    video = options.video ?? '';
  }
  getChannel() {
    return channel;
  }
  getVideo() {
    return video;
  }
  getCurrentTime() {
    return 3;
  }
  addEventListener(event: string, callback: () => void) {
    made.listeners[event] = callback;
  }
  destroy() {
    destroy();
  }
}

const Player = FakePlayer as unknown as TwitchNamespace['Player'];

describe('loadTwitchScript', () => {
  it("adds OptiGate's copy once and resolves when it has loaded", async () => {
    const first = loadTwitchScript();
    const second = loadTwitchScript();
    expect(scripts()).toHaveLength(1);
    window.Twitch = { Player };
    scripts()[0]?.dispatchEvent(new Event('load'));
    await expect(first).resolves.toEqual({ Player });
    await expect(second).resolves.toEqual({ Player });
  });

  it('rejects when the script loads without a Player', async () => {
    const attempt = loadTwitchScript();
    scripts()[0]?.dispatchEvent(new Event('load'));
    await expect(attempt).rejects.toThrow('without a Player');
  });

  it('rejects when the script fails to load, and can be tried again', async () => {
    const attempt = loadTwitchScript();
    scripts()[0]?.dispatchEvent(new Event('error'));
    await expect(attempt).rejects.toThrow('failed to load');
    void loadTwitchScript().catch(() => undefined);
    expect(scripts()).toHaveLength(1);
  });
});

describe('twitchPlayer', () => {
  it("makes the player for the channel with the page's own host as parent", () => {
    window.Twitch = { Player };
    twitchPlayer.create(
      document.createElement('div'),
      { id: 'kidstreamer', start: 0 },
      {
        onState: vi.fn(),
        onError: vi.fn(),
      },
    );
    expect(made.options).toMatchObject({
      channel: 'kidstreamer',
      parent: [window.location.hostname],
    });
  });

  it('passes each player event on with what the player shows', () => {
    window.Twitch = { Player };
    const onState = vi.fn<PlayerCallbacks['onState']>();
    const player = twitchPlayer.create(
      document.createElement('div'),
      { id: 'kidstreamer', start: 0 },
      { onState, onError: vi.fn() },
    );
    expect(Object.keys(made.listeners).sort()).toEqual([
      'ended',
      'pause',
      'play',
      'playing',
      'ready',
    ]);
    made.listeners.ready?.();
    made.listeners.playing?.();
    expect(onState.mock.calls.map((call) => call[1])).toEqual(['other', 'playing']);
    channel = 'KidStreamer';
    expect(player.shownId()).toBe('kidstreamer');
    expect(player.currentTime()).toBe(3);
    player.destroy();
    expect(destroy).toHaveBeenCalled();
  });
});

describe('twitchBroadcastPlayer', () => {
  it('makes the player for the one past broadcast and names what it shows by its id', () => {
    window.Twitch = { Player };
    const player = twitchBroadcastPlayer.create(
      document.createElement('div'),
      { id: '2601234567', start: 0 },
      { onState: vi.fn(), onError: vi.fn() },
    );
    expect(made.options).toEqual({
      video: '2601234567',
      parent: [window.location.hostname],
      width: '100%',
      height: '100%',
      autoplay: true,
    });
    expect(player.shownId()).toBe('2601234567');
    // Twitch's script may name it with a 'v' in front.
    video = 'v2601234567';
    expect(player.shownId()).toBe('2601234567');
    // Its "Up Next" moved on to another video.
    video = 'v2609999999';
    expect(player.shownId()).toBe('2609999999');
  });
});
