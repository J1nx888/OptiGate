import { act, render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';

import { setProblemRetryForTests } from './api';
import { PlayerDialog } from './PlayerDialog';
import {
  API_SCRIPT,
  resetYouTubeApiForTests,
  type YTNamespace,
  type YTPlayerOptions,
} from './youtubePlayer';

const loaded: { options?: YTPlayerOptions; shown: string; loads: string[] } = {
  shown: '',
  loads: [],
};

// Stands in for YouTube's player: window.YT is what the IFrame API
// script would set up.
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

/** The server's answer to "why didn't it play", in turn; the last repeats. */
function problemAnswers(...answers: (boolean | 'error')[]): string[] {
  const asked: string[] = [];
  server.use(
    http.get('/watch/api/v1/videos/:id/problem', ({ params }) => {
      const answer = answers[Math.min(asked.length, answers.length - 1)];
      asked.push(String(params.id));
      if (answer === 'error') return HttpResponse.json({ error: { code: 'x' } }, { status: 500 });
      return HttpResponse.json({ video_id: params.id, restricted_mode: answer });
    }),
  );
  return asked;
}

async function failThePlayer() {
  await waitFor(() => {
    expect(loaded.options).toBeDefined();
  });
  act(() => {
    loaded.options?.events.onError?.({ data: 150, target: target() });
  });
}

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
  setProblemRetryForTests(10);
  loaded.options = undefined;
  loaded.shown = '';
  loaded.loads = [];
  window.YT = { Player: FakePlayer as unknown as YTNamespace['Player'] };
});

afterEach(() => {
  resetYouTubeApiForTests();
  delete window.YT;
  delete window.onYouTubeIframeAPIReady;
  document.head.querySelectorAll(`script[src="${API_SCRIPT}"]`).forEach((script) => {
    script.remove();
  });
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
    const asked = problemAnswers(false);
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await failThePlayer();
    expect(await screen.findByText("This video can't play right now.")).toBeInTheDocument();
    // Asked twice: the proxy's row can land after the player's error.
    await waitFor(() => {
      expect(asked).toEqual(['aqz-KE-bpKQ', 'aqz-KE-bpKQ']);
    });
    expect(screen.getByText("This video can't play right now.")).toBeInTheDocument();
  });

  it('names Restricted Mode when the server saw it on this device', async () => {
    problemAnswers(true);
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await failThePlayer();
    expect(
      await screen.findByText(
        "YouTube's Restricted Mode is turned on for this device, so this video can't play. Ask a parent to turn it off.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("This video can't play right now.")).not.toBeInTheDocument();
  });

  it('names Restricted Mode when the second ask finds it', async () => {
    const asked = problemAnswers(false, true);
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await failThePlayer();
    expect(await screen.findByText(/Restricted Mode is turned on/)).toBeInTheDocument();
    expect(asked).toHaveLength(2);
  });

  it('keeps the usual message when the server cannot say', async () => {
    const asked = problemAnswers('error');
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await failThePlayer();
    await waitFor(() => {
      expect(asked).toHaveLength(1);
    });
    expect(screen.getByText("This video can't play right now.")).toBeInTheDocument();
    expect(screen.queryByText(/Restricted Mode/)).not.toBeInTheDocument();
  });

  it('says so when YouTube’s player script cannot load', async () => {
    problemAnswers(false);
    delete window.YT;
    render(<PlayerDialog video={video} onClose={() => undefined} />);
    await waitFor(() => {
      expect(document.head.querySelector(`script[src="${API_SCRIPT}"]`)).not.toBeNull();
    });
    document.head.querySelector(`script[src="${API_SCRIPT}"]`)?.dispatchEvent(new Event('error'));
    expect(await screen.findByText("This video can't play right now.")).toBeInTheDocument();
  });

  it('carries on from where the viewer left the video', async () => {
    render(<PlayerDialog video={{ ...video, resume_seconds: 200.7 }} onClose={() => undefined} />);
    await waitFor(() => {
      expect(loaded.options?.playerVars.start).toBe(200);
    });
  });
});
