import { afterEach, describe, expect, it, vi } from 'vitest';

import { API_SCRIPT, loadYouTubeApi, resetYouTubeApiForTests } from './youtubePlayer';

const scripts = () =>
  document.head.querySelectorAll<HTMLScriptElement>(`script[src="${API_SCRIPT}"]`);

afterEach(() => {
  resetYouTubeApiForTests();
  delete window.YT;
  delete window.onYouTubeIframeAPIReady;
  scripts().forEach((script) => {
    script.remove();
  });
});

// Stands in for YT.Player; only its identity matters here.
const Player = vi.fn();

describe('loadYouTubeApi', () => {
  it('adds the script once and resolves when YouTube calls back', async () => {
    const first = loadYouTubeApi();
    const second = loadYouTubeApi();
    expect(scripts()).toHaveLength(1);
    window.YT = { Player: Player as never };
    window.onYouTubeIframeAPIReady?.();
    await expect(first).resolves.toEqual({ Player });
    await expect(second).resolves.toEqual({ Player });
  });

  it('resolves at once when the API is already there', async () => {
    window.YT = { Player: Player as never };
    await expect(loadYouTubeApi()).resolves.toEqual({ Player });
    expect(scripts()).toHaveLength(0);
  });

  it('rejects when the callback comes without a Player', async () => {
    const attempt = loadYouTubeApi();
    window.onYouTubeIframeAPIReady?.();
    await expect(attempt).rejects.toThrow('without a Player');

    // Not cached: the next attempt loads the script again (internal #463).
    const retry = loadYouTubeApi();
    expect(retry).not.toBe(attempt);
    expect(scripts()).toHaveLength(1);
    window.YT = { Player: Player as never };
    window.onYouTubeIframeAPIReady?.();
    await expect(retry).resolves.toEqual({ Player });
  });

  it('rejects when the script fails to load, and can be tried again', async () => {
    const attempt = loadYouTubeApi();
    scripts()[0]?.dispatchEvent(new Event('error'));
    await expect(attempt).rejects.toThrow('failed to load');
    expect(scripts()).toHaveLength(0);
    void loadYouTubeApi().catch(() => undefined);
    expect(scripts()).toHaveLength(1);
  });
});
