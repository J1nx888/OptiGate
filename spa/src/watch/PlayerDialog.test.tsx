import { act, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';

import { PlayerDialog } from './PlayerDialog';
import type * as PlayerModule from './player';
import type { YTPlayerOptions } from './player';

const loaded: { options?: YTPlayerOptions; shown: string; loads: string[]; fail: boolean } = {
  shown: '',
  loads: [],
  fail: false,
};

vi.mock('./player', async (importOriginal) => {
  const actual = await importOriginal<typeof PlayerModule>();
  class FakePlayer {
    constructor(_el: HTMLElement, options: YTPlayerOptions) {
      loaded.options = options;
      loaded.shown = options.videoId;
    }
    getVideoData() {
      return { video_id: loaded.shown };
    }
    getCurrentTime() {
      return 7;
    }
    loadVideoById(id: string) {
      loaded.loads.push(id);
      loaded.shown = id;
    }
    destroy() {
      /* nothing */
    }
  }
  return {
    ...actual,
    loadYouTubeApi: vi.fn(() =>
      loaded.fail ? Promise.reject(new Error('offline')) : Promise.resolve({ Player: FakePlayer }),
    ),
  };
});

const video = {
  video_id: 'aqz-KE-bpKQ',
  title: 'Bunny',
  channel_id: 'UC1',
  channel_title: 'B',
  thumbnail_url: null,
  published_at: null,
  duration_seconds: 60,
  is_short: 0,
};

const target = () => ({
  getVideoData: () => ({ video_id: loaded.shown }),
  getCurrentTime: () => 7,
  loadVideoById: (id: string) => {
    loaded.loads.push(id);
    loaded.shown = id;
  },
  destroy: () => undefined,
});

function captureEvents(): { event: string; video_id: string }[] {
  const events: { event: string; video_id: string }[] = [];
  server.use(
    http.post('/watch/api/v1/events', async ({ request }) => {
      events.push((await request.json()) as { event: string; video_id: string });
      return HttpResponse.json({ ok: true });
    }),
  );
  return events;
}

beforeEach(() => {
  loaded.options = undefined;
  loaded.shown = '';
  loaded.loads = [];
  loaded.fail = false;
});

describe('PlayerDialog', () => {
  it('embeds from the nocookie host without related videos from other channels', async () => {
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options).toBeDefined();
    });
    expect(loaded.options?.host).toBe('https://www.youtube-nocookie.com');
    expect(loaded.options?.playerVars.rel).toBe(0);
    expect(loaded.options?.playerVars.start).toBeUndefined();
    expect(screen.getByRole('dialog', { name: 'Bunny' })).toBeInTheDocument();
  });

  it('reports play, pause and end', async () => {
    const events = captureEvents();
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options).toBeDefined();
    });
    for (const data of [1, 2, 0])
      loaded.options?.events.onStateChange?.({ data, target: target() });
    await waitFor(() => {
      expect(events.map((e) => e.event)).toEqual(['play', 'pause', 'end']);
    });
  });

  it('reports and undoes a switch to a different video', async () => {
    const events = captureEvents();
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options).toBeDefined();
    });
    loaded.shown = 'dQw4w9WgXcQ';
    loaded.options?.events.onStateChange?.({ data: 1, target: target() });
    expect(loaded.loads).toContain('aqz-KE-bpKQ');
    await waitFor(() => {
      expect(events).toContainEqual({
        video_id: 'dQw4w9WgXcQ',
        event: 'unapproved',
        position: null,
      });
    });
  });

  it('reports a pause when closed while playing', async () => {
    const events = captureEvents();
    const { unmount } = render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options).toBeDefined();
    });
    loaded.options?.events.onStateChange?.({ data: 1, target: target() });
    unmount();
    await waitFor(() => {
      expect(events.map((e) => e.event)).toEqual(['play', 'pause']);
    });
  });

  it('says so when the video cannot play', async () => {
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options).toBeDefined();
    });
    act(() => {
      loaded.options?.events.onError?.({ data: 150, target: target() });
    });
    expect(await screen.findByText("This video can't play right now.")).toBeInTheDocument();
  });

  it('says so when YouTube’s player script cannot load', async () => {
    loaded.fail = true;
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    expect(await screen.findByText("This video can't play right now.")).toBeInTheDocument();
  });

  it('carries on from where the viewer left the video', async () => {
    render(<PlayerDialog video={{ ...video, resume_seconds: 200.7 }} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options?.playerVars.start).toBe(200);
    });
  });
});
