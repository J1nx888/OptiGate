import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { CheckAnswer, LinkedVideo, LinkedVideoAnswer, RequestsAnswer } from './api';
import { CheckScreen } from './CheckScreen';

const NO_REQUESTS: RequestsAnswer = { recent: [], requests: [], youtube_waiting: 0 };

const VIDEO: LinkedVideo = {
  video_id: 'abc123XYZ00',
  title: 'How Volcanoes Work',
  channel_id: 'UCabcdefghijklmnopqrstuv',
  channel_title: 'Science Kids',
  thumbnail_url: null,
  approved: false,
  requested: false,
  channel_approved: false,
  channel_requested: false,
};

beforeEach(() => {
  server.use(http.get('/kids/api/v1/requests', () => HttpResponse.json(NO_REQUESTS)));
});

function serve(youtube: LinkedVideoAnswer) {
  const body: CheckAnswer = {
    host: 'youtu.be',
    verdict: 'allowed',
    cause: null,
    until: null,
    enforced: true,
    lists_checked: true,
    ask: null,
    youtube,
  };

  server.use(http.post('/kids/api/v1/check', () => HttpResponse.json(body)));
}

async function check() {
  const user = userEvent.setup();

  renderWatch(<CheckScreen zone="America/New_York" />);
  await user.type(screen.getByLabelText('Site address'), 'https://youtu.be/abc123XYZ00');
  await user.click(screen.getByRole('button', { name: 'Check' }));

  return user;
}

describe('YouTubeAnswer', () => {
  it('shows the video instead of a verdict on the site, and asks for it and its channel', async () => {
    const asked: unknown[] = [];
    server.use(
      http.post('/kids/api/v1/youtube/requests', async ({ request }) => {
        asked.push(await request.json());
        return HttpResponse.json(
          { notice: { code: 'watch.request.sent', text: 'Sent' } },
          { status: 201 },
        );
      }),
    );
    serve({ video: VIDEO, problem: null });
    const user = await check();

    expect(await screen.findByText('YouTube is on your Watch page')).toBeInTheDocument();
    expect(screen.getByText('How Volcanoes Work')).toBeInTheDocument();
    expect(screen.getByText('From Science Kids')).toBeInTheDocument();
    expect(screen.queryByText('youtu.be is allowed')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Ask to watch How Volcanoes Work' }));
    expect(await screen.findByText('Video asked for')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Ask for the channel Science Kids' }));
    expect(await screen.findByText('Channel asked for')).toBeInTheDocument();
    expect(screen.getByText(/It's in My requests on the Watch page/)).toBeInTheDocument();
    expect(asked).toEqual([
      { kind: 'video', target_id: 'abc123XYZ00' },
      { kind: 'channel', target_id: 'UCabcdefghijklmnopqrstuv' },
    ]);
  });

  it('links a video already approved to the Watch page, through its channel when that is approved', async () => {
    serve({ video: { ...VIDEO, approved: true, channel_approved: true }, problem: null });
    await check();

    const watch = await screen.findByRole('link', { name: 'Watch it' });
    expect(watch).toHaveAttribute('href', '/watch#channel=UCabcdefghijklmnopqrstuv');
    expect(screen.queryByRole('button', { name: /^Ask/ })).not.toBeInTheDocument();
  });

  it('shows what was already asked, and hides asking for a channel already approved', async () => {
    serve({ video: { ...VIDEO, requested: true, channel_approved: true }, problem: null });
    await check();

    expect(await screen.findByText('Video asked for')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /channel/ })).not.toBeInTheDocument();
  });

  it("says why a video can't be asked for", async () => {
    serve({
      video: null,
      problem: { code: 'watch.link.limit', text: 'server text', params: {} },
    });
    await check();

    expect(await screen.findByText("This video can't be asked for here")).toBeInTheDocument();
    expect(
      screen.getByText("You've used today's searches. Try again tomorrow."),
    ).toBeInTheDocument();
  });

  it('says why asking failed', async () => {
    server.use(
      http.post('/kids/api/v1/youtube/requests', () =>
        HttpResponse.json(
          { error: { code: 'watch.request.limit_reached', text: 'x' } },
          { status: 429 },
        ),
      ),
    );
    serve({ video: VIDEO, problem: null });
    const user = await check();

    await user.click(
      await screen.findByRole('button', { name: 'Ask to watch How Volcanoes Work' }),
    );
    expect(
      await screen.findByText(
        'You have lots of requests waiting. Wait for a parent to answer some first.',
      ),
    ).toBeInTheDocument();
  });
});
