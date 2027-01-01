import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

import type { CheckAnswer, KnownHome, RequestsAnswer } from './api';
import { CheckScreen } from './CheckScreen';
import { KidsApp } from './KidsApp';

const ZONE = 'America/New_York';

const NO_REQUESTS: RequestsAnswer = { recent: [], requests: [], youtube_waiting: 0 };

beforeEach(() => {
  server.use(http.get('/kids/api/v1/requests', () => HttpResponse.json(NO_REQUESTS)));
});

function answer(over: Partial<CheckAnswer>): CheckAnswer {
  return {
    host: 'games.example',
    verdict: 'allowed',
    cause: null,
    until: null,
    enforced: true,
    lists_checked: true,
    ask: null,
    youtube: null,
    ...over,
  };
}

/** Serves one answer and records what the page sent. */
function serve(body: CheckAnswer) {
  const sent: { site?: string; marked?: string | null } = {};

  server.use(
    http.post('/kids/api/v1/check', async ({ request }) => {
      sent.site = ((await request.json()) as { site: string }).site;
      sent.marked = request.headers.get('X-OptiGate-Kids');
      return HttpResponse.json(body);
    }),
  );

  return sent;
}

async function check(site: string) {
  const user = userEvent.setup();

  await user.type(screen.getByLabelText('Site address'), site);
  await user.click(screen.getByRole('button', { name: 'Check' }));
}

describe('CheckScreen', () => {
  it('sends what was typed, marked as its own request, and says a site is allowed', async () => {
    const sent = serve(answer({ host: 'unlisted.example' }));
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('  https://unlisted.example/page ');

    expect(await screen.findByText('unlisted.example is allowed')).toBeInTheDocument();
    expect(sent).toEqual({ site: 'https://unlisted.example/page', marked: '1' });
  });

  it("says nothing blocks a site once the safety filters were asked, and less when they weren't", async () => {
    const user = userEvent.setup();
    serve(answer({ host: 'fine.example' }));
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('fine.example');

    expect(await screen.findByText('Nothing blocks it for you right now.')).toBeInTheDocument();

    serve(answer({ host: 'fine.example', lists_checked: false }));
    await user.clear(screen.getByLabelText('Site address'));
    await check('fine.example');

    expect(
      await screen.findByText(/A safety filter can still block some sites/),
    ).toBeInTheDocument();
  });

  it('says a safety filter blocks a site, with nothing to ask for', async () => {
    serve(
      answer({
        host: 'ads.example',
        verdict: 'blocked',
        cause: { kind: 'safety_filter', name: '', category: '' },
      }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('ads.example');

    expect(await screen.findByText('ads.example is blocked')).toBeInTheDocument();
    expect(
      screen.getByText("A safety filter blocks this site. It can't be asked for."),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Ask a parent/ })).not.toBeInTheDocument();
  });

  it('says it could not check when the safety filter did not answer', async () => {
    serve(answer({ host: 'fine.example', verdict: 'unknown' }));
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('fine.example');

    expect(await screen.findByText("We couldn't check fine.example")).toBeInTheDocument();
    expect(
      screen.getByText("The safety filter didn't answer. Try again in a minute."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/is allowed/)).not.toBeInTheDocument();
  });

  it('names the category that blocks a site', async () => {
    serve(
      answer({ verdict: 'blocked', cause: { kind: 'category', name: 'Games', category: 'Games' } }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('games.example');

    expect(await screen.findByText('games.example is blocked')).toBeInTheDocument();
    expect(screen.getByText('Games is blocked for you.')).toBeInTheDocument();
  });

  it('explains a site a parent has not allowed, a paused device and a missing certificate', async () => {
    const user = userEvent.setup();
    renderWatch(<CheckScreen zone={ZONE} />);
    const cases = [
      ['domain', "A parent hasn't allowed this site for you."],
      ['paused', 'A parent paused this device, so everything is off.'],
      ['needs_certificate', /only opens on a device that has OptiGate's certificate/],
    ] as const;

    for (const [kind, words] of cases) {
      serve(answer({ verdict: 'blocked', cause: { kind, name: '', category: '' } }));
      await user.clear(screen.getByLabelText('Site address'));
      await check('games.example');
      expect(await screen.findByText(words)).toBeInTheDocument();
    }
  });

  it('says when a schedule block ends, in the household time zone', async () => {
    serve(
      answer({
        verdict: 'blocked_now',
        cause: { kind: 'schedule', name: 'School', category: 'Video' },
        until: '2026-10-09T19:00:00Z',
      }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('video.example');

    expect(await screen.findByText('games.example is blocked right now')).toBeInTheDocument();
    expect(
      screen.getByText('Video is blocked during School. It ends at 3:00 PM.'),
    ).toBeInTheDocument();
  });

  it('explains a lockout with no known end', async () => {
    serve(
      answer({
        verdict: 'blocked_now',
        cause: { kind: 'lockout', name: 'Bedtime', category: '' },
      }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('games.example');

    expect(await screen.findByText('Bedtime: the internet is off.')).toBeInTheDocument();
  });

  it('points YouTube at the Watch page', async () => {
    serve(
      answer({ host: 'youtube.com', verdict: 'watch_page', service: 'YouTube', url: '/watch' }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('youtube.com');

    expect(await screen.findByText('YouTube is watched on the Watch page')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the Watch page' })).toHaveAttribute(
      'href',
      '/watch',
    );
  });

  it('says so when the device is not filtered, and when filtering is not running', async () => {
    serve(answer({ verdict: 'not_filtered', enforced: false }));
    const first = renderWatch(<CheckScreen zone={ZONE} />);
    await check('games.example');
    expect(await screen.findByText('Nothing is blocked on this device')).toBeInTheDocument();
    expect(screen.queryByText(/Filtering isn't running/)).not.toBeInTheDocument();
    first.unmount();

    serve(
      answer({
        verdict: 'blocked',
        cause: { kind: 'domain', name: '', category: '' },
        enforced: false,
      }),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('games.example');
    expect(await screen.findByText(/Filtering isn't running at the moment/)).toBeInTheDocument();
  });

  it('asks for an address before sending anything', async () => {
    const sent = serve(answer({}));
    renderWatch(<CheckScreen zone={ZONE} />);
    await userEvent.setup().click(screen.getByRole('button', { name: 'Check' }));

    expect(await screen.findByText('Enter a site address first.')).toBeInTheDocument();
    expect(sent.site).toBeUndefined();
  });

  it("shows the server's refusal next to the box", async () => {
    server.use(
      http.post('/kids/api/v1/check', () =>
        HttpResponse.json(
          {
            error: {
              code: 'kids.check.not_a_site',
              text: "That doesn't look like a site address.",
              field: 'site',
            },
          },
          { status: 400 },
        ),
      ),
    );
    renderWatch(<CheckScreen zone={ZONE} />);
    await check('not a site');

    expect(await screen.findByText("That doesn't look like a site address.")).toBeInTheDocument();
    expect(screen.getByLabelText('Site address')).toBeInvalid();
  });
});

describe('KidsApp sections', () => {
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

  it('moves between Home and Check with the section bar', async () => {
    server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)));
    renderWatch(<KidsApp />);
    const user = userEvent.setup();

    expect(await screen.findByRole('heading', { level: 1, name: 'Hi, Alex' })).toBeInTheDocument();
    const bar = screen.getByRole('navigation', { name: 'Kids Dashboard sections' });
    expect(bar).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Check' }));
    expect(screen.getByRole('heading', { level: 1, name: 'Is it blocked?' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Something not working?' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Home' }));
    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1, name: 'Hi, Alex' })).toBeInTheDocument();
    });
  });

  describe('arriving from a block page (internal #210)', () => {
    afterEach(() => {
      window.history.replaceState(null, '', '/');
    });

    it('opens on Check and looks up the site the block page named, once', async () => {
      server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)));
      const sent = serve(
        answer({
          verdict: 'blocked',
          cause: { kind: 'category', name: 'Games', category: 'Games' },
        }),
      );
      window.history.replaceState(null, '', '/kids#check=games.example');
      renderWatch(<KidsApp />);

      expect(await screen.findByText('games.example is blocked')).toBeInTheDocument();
      expect(screen.getByLabelText('Site address')).toHaveValue('games.example');
      expect(sent.site).toBe('games.example');
      // A reload or the back button must not look it up again.
      expect(window.location.hash).toBe('');
    });

    it('opens on Check with nothing looked up when no site is named', async () => {
      server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)));
      const sent = serve(answer({}));
      window.history.replaceState(null, '', '/kids#check');
      renderWatch(<KidsApp />);

      expect(
        await screen.findByRole('heading', { level: 1, name: 'Is it blocked?' }),
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Site address')).toHaveValue('');
      expect(sent.site).toBeUndefined();
    });

    it('shows the refusal for a name that is not a site, as if it had been typed', async () => {
      server.use(
        http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)),
        http.post('/kids/api/v1/check', () =>
          HttpResponse.json(
            {
              error: {
                code: 'kids.check.not_a_site',
                message: "That doesn't look like a site address.",
                field: 'site',
              },
            },
            { status: 400 },
          ),
        ),
      );
      window.history.replaceState(null, '', '/kids#check=%E0%A4%A');
      renderWatch(<KidsApp />);

      expect(
        await screen.findByRole('heading', { level: 1, name: 'Is it blocked?' }),
      ).toBeInTheDocument();
      expect(screen.getByLabelText('Site address')).toHaveValue('');
    });

    it('stays on Home for any other address', async () => {
      server.use(http.get('/kids/api/v1/home', () => HttpResponse.json(HOME)));
      window.history.replaceState(null, '', '/kids#requests');
      renderWatch(<KidsApp />);

      expect(
        await screen.findByRole('heading', { level: 1, name: 'Hi, Alex' }),
      ).toBeInTheDocument();
    });
  });

  it('has no section bar for a device OptiGate does not know', async () => {
    server.use(http.get('/kids/api/v1/home', () => HttpResponse.json({ known: false })));
    renderWatch(<KidsApp />);

    expect(await screen.findByText("This device isn't set up yet")).toBeInTheDocument();
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
  });
});
