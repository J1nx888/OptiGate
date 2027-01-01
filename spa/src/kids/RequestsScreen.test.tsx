import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { CheckAnswer, KidRequest, KnownHome, RecentBlock, RequestsAnswer } from './api';
import { CheckScreen } from './CheckScreen';
import { KidsApp } from './KidsApp';
import { RequestsScreen } from './RequestsScreen';

const ZONE = 'America/New_York';
const STAMP = '2026-10-09T17:00:00Z';

const GAMES: RecentBlock = {
  id: 7,
  site: 'games.example',
  show: null,
  cause: { kind: 'category', name: 'Games' },
  ask: 'can',
};

function requests(over: Partial<RequestsAnswer> = {}): RequestsAnswer {
  return { recent: [], requests: [], youtube_waiting: 0, ...over };
}

function request(id: number, over: Partial<KidRequest>): KidRequest {
  return {
    id,
    site: 'games.example',
    show: null,
    state: 'waiting',
    asked_at: STAMP,
    answered_at: null,
    ...over,
  };
}

/** Serves the list, and records what "Ask a parent" sends. After an ask
 *  the list is served again as `after`. */
function serve(before: RequestsAnswer, after: RequestsAnswer = before) {
  const sent: unknown[] = [];

  server.use(
    http.get('/kids/api/v1/requests', () => HttpResponse.json(sent.length ? after : before)),
    http.post('/kids/api/v1/requests', async ({ request: asked }) => {
      sent.push(await asked.json());
      return HttpResponse.json({ site: 'games.example', ask: 'waiting' }, { status: 201 });
    }),
  );

  return sent;
}

function blocked(over: Partial<CheckAnswer> = {}): CheckAnswer {
  return {
    host: 'games.example',
    verdict: 'blocked',
    cause: { kind: 'category', name: 'Games', category: 'Games' },
    until: null,
    enforced: true,
    lists_checked: true,
    ask: 'can',
    youtube: null,
    ...over,
  };
}

async function check(answer: CheckAnswer) {
  server.use(http.post('/kids/api/v1/check', () => HttpResponse.json(answer)));
  const user = userEvent.setup();

  await user.type(screen.getByLabelText('Site address'), 'games.example');
  await user.click(screen.getByRole('button', { name: 'Check' }));
  await screen.findByText('games.example is blocked');

  return user;
}

describe('asking a parent from the checker', () => {
  it('asks for a blocked site and then shows it is waiting, without checking again', async () => {
    const sent = serve(requests());
    renderWatch(<CheckScreen zone={ZONE} />);
    const user = await check(blocked());

    await user.click(screen.getByRole('button', { name: 'Ask a parent for games.example' }));

    expect(await screen.findByText('Waiting for a parent')).toBeInTheDocument();
    expect(sent).toEqual([{ site: 'games.example' }]);
    expect(screen.queryByRole('button', { name: /Ask a parent/ })).not.toBeInTheDocument();
  });

  it('shows a request that is already waiting, or was turned down, instead of the button', async () => {
    serve(requests());
    const first = renderWatch(<CheckScreen zone={ZONE} />);
    await check(blocked({ ask: 'waiting' }));
    expect(screen.getByText('Waiting for a parent')).toBeInTheDocument();
    first.unmount();

    renderWatch(<CheckScreen zone={ZONE} />);
    await check(blocked({ ask: 'declined' }));
    expect(screen.getByText('A parent said no. You can ask again later.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Ask a parent/ })).not.toBeInTheDocument();
  });

  it('offers nothing to ask when the block cannot be asked around', async () => {
    serve(requests());
    renderWatch(<CheckScreen zone={ZONE} />);
    await check(blocked({ cause: { kind: 'paused', name: '', category: '' }, ask: null }));

    expect(screen.queryByRole('button', { name: /Ask a parent/ })).not.toBeInTheDocument();
  });

  it('says why when the server does not take the request', async () => {
    serve(requests());
    renderWatch(<CheckScreen zone={ZONE} />);
    const user = await check(blocked());
    server.use(
      http.post('/kids/api/v1/requests', () =>
        HttpResponse.json(
          {
            error: {
              code: 'kids.ask.limit',
              text: 'You have 10 requests waiting.',
              params: { count: 10 },
            },
          },
          { status: 409 },
        ),
      ),
    );

    await user.click(screen.getByRole('button', { name: 'Ask a parent for games.example' }));

    expect(
      await screen.findByText(
        'You have 10 requests waiting. Wait for a parent to answer some first.',
      ),
    ).toBeInTheDocument();
  });
});

describe('recently blocked on this device', () => {
  it('lists each block with its reason and asks for one', async () => {
    const show: RecentBlock = {
      id: 8,
      site: 'www.crunchyroll.com',
      show: 'Frieren',
      cause: { kind: 'show', name: 'Frieren' },
      ask: 'waiting',
    };
    const school: RecentBlock = {
      id: 9,
      site: 'video.example',
      show: null,
      cause: { kind: 'schedule', name: 'School' },
      ask: null,
    };
    const sent = serve(
      requests({ recent: [GAMES, show, school] }),
      requests({ recent: [{ ...GAMES, ask: 'waiting' }, show, school] }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);

    const list = await screen.findByRole('region', { name: 'Recently blocked on this device' });
    expect(within(list).getByText('Games is blocked')).toBeInTheDocument();
    expect(within(list).getByText('Frieren')).toBeInTheDocument();
    expect(within(list).getByText("This show isn't approved")).toBeInTheDocument();
    expect(within(list).getByText('Blocked during School')).toBeInTheDocument();
    // One thing to ask for: the show is waiting, the schedule can't be asked around.
    expect(within(list).getAllByRole('button')).toHaveLength(1);

    await userEvent
      .setup()
      .click(within(list).getByRole('button', { name: 'Ask a parent for games.example' }));

    await waitFor(() => {
      expect(within(list).queryByRole('button')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([{ log_id: 7 }]);
  });

  it('is not shown when nothing was blocked', async () => {
    serve(requests());
    renderWatch(<CheckScreen zone={ZONE} />);

    await screen.findByRole('heading', { name: 'Is it blocked?' });
    expect(screen.queryByText('Recently blocked on this device')).not.toBeInTheDocument();
  });
});

describe('RequestsScreen', () => {
  it('lists what was asked for and what became of it', async () => {
    serve(
      requests({
        requests: [
          request(1, {}),
          request(2, { site: 'www.crunchyroll.com', show: 'Frieren', state: 'approved' }),
          request(3, { site: 'video.example', state: 'declined' }),
        ],
        youtube_waiting: 2,
      }),
    );
    renderWatch(<RequestsScreen />);

    expect(await screen.findByText('games.example')).toBeInTheDocument();
    expect(screen.getByText('Waiting for a parent')).toBeInTheDocument();
    expect(screen.getByText('Frieren')).toBeInTheDocument();
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.getByText('Not approved')).toBeInTheDocument();
    expect(screen.getByText('You have 2 YouTube requests waiting.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See them on the Watch page' })).toHaveAttribute(
      'href',
      '/watch',
    );
  });

  it('says so when nothing was asked for, and when it cannot be reached', async () => {
    serve(requests());
    const first = renderWatch(<RequestsScreen />);
    expect(await screen.findByText(/You haven't asked for anything yet/)).toBeInTheDocument();
    expect(screen.queryByText(/YouTube request/)).not.toBeInTheDocument();
    first.unmount();

    server.use(http.get('/kids/api/v1/requests', () => HttpResponse.json({}, { status: 500 })));
    renderWatch(<RequestsScreen />);
    expect(await screen.findByRole('alert', {}, { timeout: 5000 })).toBeInTheDocument();
  });
});

describe('the Requests section', () => {
  const HOME: KnownHome = {
    known: true,
    person: 'Alex',
    device: { name: 'Tablet', status: 'filtered', group: null },
    time_zone: ZONE,
    rules: {
      now: { kind: 'none', schedules: [] },
      holiday: null,
      shifted: false,
      until: null,
      next: null,
    },
    tiles: [],
    news_unseen: 0,
    alerts: { offered: false, public_key: null, subscribed: false },
  };

  it('counts what is waiting in the section bar and opens the list', async () => {
    server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)));
    serve(
      requests({
        requests: [request(1, {}), request(2, { site: 'old.example', state: 'approved' })],
      }),
    );
    renderWatch(<KidsApp />);

    await userEvent.setup().click(await screen.findByRole('button', { name: 'Requests (1)' }));

    expect(screen.getByRole('heading', { level: 1, name: 'My requests' })).toBeInTheDocument();
    expect(await screen.findByText('games.example')).toBeInTheDocument();
  });
});
