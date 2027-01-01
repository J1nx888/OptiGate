import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { SiteAnswer, SiteCheck, SiteRule } from '@/api/endpoints/siteCheck';
import type { AccessSelection } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { CanTheyOpenIt } from './CanTheyOpenIt';

const AVA = 5;
const NOBODY: AccessSelection = {
  is_global: false,
  user_ids: [],
  group_ids: [],
  device_ids: [],
};

const answer = (over: Partial<SiteAnswer> = {}): SiteAnswer => ({
  devices: ['Tablet'],
  verdict: 'allowed',
  unsure: null,
  cause: null,
  until: null,
  inside: null,
  service: null,
  rule: null,
  allow: null,
  ...over,
});

const rule = (kind: SiteRule['kind'], id: number | null = null, path: string | null = null) => ({
  kind,
  id,
  path,
});

const cause = (kind: NonNullable<SiteAnswer['cause']>['kind'], name = '', category = '') => ({
  kind,
  name,
  category,
});

const NEW_FOR_GAMES = {
  how: 'new',
  id: null,
  site: 'games.example',
  category: 'Games',
} as const;

const GAMES_BLOCKED = answer({
  verdict: 'blocked',
  cause: cause('category', 'Games', 'Games'),
  rule: rule('category', 3),
  allow: NEW_FOR_GAMES,
});

/** Serves one check result; returns what was asked. */
function serve(answers: SiteAnswer[], over: Partial<SiteCheck> = {}) {
  const asked: Record<string, string>[] = [];
  server.use(
    http.get('/api/v1/meta', () => HttpResponse.json({ household_time_zone: 'America/New_York' })),
    http.get('/api/v1/lookups/entities', () =>
      HttpResponse.json({
        users: [
          { id: AVA, label: 'Ava', username: 'ava' },
          { id: 6, label: 'Ben', username: 'ben' },
        ],
        groups: [],
        devices: [],
      }),
    ),
    http.get('/api/v1/site-check', ({ request }) => {
      asked.push(Object.fromEntries(new URL(request.url).searchParams));
      return HttpResponse.json({
        host: 'games.example',
        person: { id: AVA, name: 'Ava' },
        enforced: true,
        answers,
        ...over,
      } satisfies SiteCheck);
    }),
  );
  return asked;
}

const show = () =>
  renderWithRouter(
    [
      {
        path: '/',
        element: (
          <>
            <CanTheyOpenIt />
            <ConfirmDialog />
          </>
        ),
      },
    ],
    '/',
  );

async function check(site = 'games.example') {
  await userEvent.type(await screen.findByRole('textbox', { name: 'Site' }), site);
  await userEvent.click(screen.getByRole('button', { name: 'Check' }));
  return screen.findByRole('region', { name: 'Answer' });
}

const saved = () =>
  HttpResponse.json({ notice: { code: 'x', text: 'Saved.', params: {}, level: 'success' } });

afterEach(() => {
  vi.useRealTimers();
});

describe('CanTheyOpenIt', () => {
  it('asks for the picked child and the site as typed, and the same check again on a second press', async () => {
    const asked = serve([answer()]);
    show();
    await userEvent.click(await screen.findByRole('combobox', { name: 'Who' }));
    await userEvent.click(screen.getByRole('option', { name: 'Ben' }));
    await check('https://games.example/play');
    await userEvent.click(screen.getByRole('button', { name: 'Check' }));

    await waitFor(() => {
      expect(asked).toHaveLength(2);
    });
    expect(asked[1]).toEqual({ user: '6', site: 'https://games.example/play' });
  });

  it('asks nothing until a site is typed, and says so', async () => {
    const asked = serve([answer()]);
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'Check' }));

    expect(screen.getByText('Enter a site first.')).toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it('takes the answer away when another child is picked', async () => {
    serve([answer()]);
    show();
    await check();
    await userEvent.click(screen.getByRole('combobox', { name: 'Who' }));
    await userEvent.click(screen.getByRole('option', { name: 'Ben' }));

    expect(screen.queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument();
  });

  it('takes the answer away when another site is typed', async () => {
    serve([GAMES_BLOCKED]);
    show();
    await check();
    await userEvent.type(screen.getByRole('textbox', { name: 'Site' }), '.org');

    expect(screen.queryByRole('region', { name: 'Answer' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Allow for Ava' })).not.toBeInTheDocument();
  });

  it('asks again by itself, as the DNS server follows a rule a little after it is saved', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const asked = serve([GAMES_BLOCKED]);
    show();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.type(await screen.findByRole('textbox', { name: 'Site' }), 'games.example');
    await user.click(screen.getByRole('button', { name: 'Check' }));
    expect(await screen.findByText('No')).toBeInTheDocument();

    const later = serve([answer()]);
    await vi.advanceTimersByTimeAsync(15_500);

    expect(await screen.findByText('Yes')).toBeInTheDocument();
    expect([asked.length, later.length]).toEqual([1, 1]);
  });

  const WORDS: [string, SiteAnswer, string, string | null][] = [
    ['Yes|No rule blocks it for Ava.', answer(), 'Yes', null],
    [
      'Only some of its pages|2 pages are allowed, the rest is blocked.',
      answer({ inside: { pages: 2, service: null }, rule: rule('site', 4) }),
      'pages',
      '/domains/4',
    ],
    [
      'Only what is approved|Crunchyroll opens for Ava, with only what you approved there.',
      answer({ inside: { pages: null, service: 'Crunchyroll' }, rule: rule('site', 4) }),
      'approved',
      '/domains/4',
    ],
    ['No|Games is always blocked.', GAMES_BLOCKED, 'category', '/categories/3'],
    [
      'No, not right now|Social media is blocked during School.',
      answer({
        verdict: 'blocked_now',
        cause: cause('schedule', 'School', 'Social media'),
        rule: rule('schedule', 9),
      }),
      'schedule',
      '/schedules/9',
    ],
    [
      'No, not right now|No internet during Bedtime.',
      answer({
        verdict: 'blocked_now',
        cause: cause('lockout', 'Bedtime'),
        rule: rule('schedule', 9),
      }),
      'lockout',
      '/schedules/9',
    ],
    [
      "No|This site is only for the people you picked, and Ava isn't one of them.",
      answer({ verdict: 'blocked', cause: cause('domain'), rule: rule('site', 4) }),
      'domain',
      '/domains/4',
    ],
    [
      "No|Ava's internet is paused.",
      answer({ verdict: 'blocked', cause: cause('paused'), rule: rule('person', AVA) }),
      'paused person',
      '/users/5',
    ],
    [
      'No|This device is paused.',
      answer({ verdict: 'blocked', cause: cause('paused'), rule: rule('device', 7) }),
      'paused device',
      '/devices/7',
    ],
    [
      'No|The internet is paused for the whole house.',
      answer({ verdict: 'blocked', cause: cause('paused'), rule: rule('household') }),
      'paused house',
      '/devices',
    ],
    [
      'No|Only some of its pages are allowed, and OptiGate can check pages only on a device with its certificate.',
      answer({ verdict: 'blocked', cause: cause('needs_certificate'), rule: rule('device', 7) }),
      'certificate',
      '/devices/7',
    ],
    [
      'No|It is on a list of ads, trackers or harmful sites.',
      answer({ verdict: 'blocked', cause: cause('safety_filter'), rule: rule('filters') }),
      'lists',
      '/rules?tab=filters#filter-lists',
    ],
    [
      'No|The Discord settings block it for Ava.',
      answer({
        verdict: 'blocked',
        cause: cause('safety_filter'),
        service: 'Discord',
        rule: rule('integration', null, 'integrations/discord'),
      }),
      'integration',
      '/integrations/discord',
    ],
    [
      'Only on the Watch page|Ava watches YouTube on the Watch page. Its own site is blocked.',
      answer({
        verdict: 'watch_page',
        service: 'YouTube',
        rule: rule('integration', null, 'integrations/youtube'),
      }),
      'watch page',
      '/integrations/youtube',
    ],
    [
      "Yes|OptiGate doesn't filter this device.",
      answer({ verdict: 'not_filtered' }),
      'not filtered',
      null,
    ],
    [
      "Can't say for certain|This device isn't connected right now, so not every list could be checked.",
      answer({ verdict: 'unknown', unsure: 'no_address' }),
      'no address',
      null,
    ],
    [
      "Can't say for certain|The DNS server didn't answer, so not every list could be checked. Try again in a minute.",
      answer({ verdict: 'unknown', unsure: 'no_answer' }),
      'no answer',
      null,
    ],
  ];

  it.each(WORDS)('says "%s"', async (words, given, _name, path) => {
    serve([given]);
    show();
    const region = await check();
    for (const text of words.split('|')) expect(within(region).getByText(text)).toBeInTheDocument();

    const link = within(region).queryByRole('link', { name: 'Open the rule' });
    if (path === null) expect(link).not.toBeInTheDocument();
    else expect(link).toHaveAttribute('href', path);
  });

  it('says until when, in the household zone', async () => {
    const until = '2020-10-09T19:00:00Z';
    serve([
      answer({
        verdict: 'blocked_now',
        cause: cause('schedule', 'School', 'Social media'),
        until,
      }),
    ]);
    show();
    const region = await check();

    expect(within(region).getByText(/during School, until Fri 3:00 PM\.$/)).toBeInTheDocument();
  });

  it('says first that nothing is certain while OptiGate is not filtering, or the device has not signed in', async () => {
    serve([answer({ unsure: 'signing_in' })]);
    show();
    const region = await check();
    expect(region.textContent).toMatch(/^This device hasn't signed in .* isn't certain.*Yes/);

    serve([answer()], { enforced: false });
    await userEvent.click(screen.getByRole('button', { name: 'Check' }));
    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'Answer' }).textContent).toMatch(
        /^OptiGate isn't filtering right now.*Yes/,
      );
    });
  });

  it('names the devices only when they differ', async () => {
    serve([answer({ devices: ['Phone', 'Laptop'] }), { ...GAMES_BLOCKED, devices: ['Tablet'] }]);
    show();
    const region = await check();

    expect(within(region).getByText('Phone, Laptop')).toBeInTheDocument();
    expect(within(region).getByText('Tablet')).toBeInTheDocument();

    serve([answer({ devices: ['Phone', 'Laptop'] })]);
    await userEvent.click(screen.getByRole('button', { name: 'Check' }));
    await waitFor(() => {
      expect(screen.queryByText('Phone, Laptop')).not.toBeInTheDocument();
    });
  });

  it('says so when the child has no devices', async () => {
    serve([]);
    show();
    await userEvent.type(await screen.findByRole('textbox', { name: 'Site' }), 'games.example');
    await userEvent.click(screen.getByRole('button', { name: 'Check' }));

    expect(await screen.findByText(/^Ava has no devices yet/)).toBeInTheDocument();
  });

  it('shows why the server refused a check', async () => {
    serve([]);
    server.use(
      http.get('/api/v1/site-check', () =>
        HttpResponse.json(
          { error: { code: 'kids.check.not_a_site', text: 'x', params: {}, field: 'site' } },
          { status: 400 },
        ),
      ),
    );
    show();
    await userEvent.type(await screen.findByRole('textbox', { name: 'Site' }), 'games');
    await userEvent.click(screen.getByRole('button', { name: 'Check' }));

    expect(await screen.findByText("That doesn't look like a site address.")).toBeInTheDocument();
  });

  it('Allow for a child makes a site always allowed for that child only, after asking, then checks again', async () => {
    const asked = serve([GAMES_BLOCKED]);
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/allowlist', async ({ request }) => {
        sent.push(await request.json());
        return saved();
      }),
    );
    show();
    await check();
    await userEvent.click(screen.getByRole('button', { name: 'Allow for Ava' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(
      'Ava can then always open games.example, except when the internet is off.',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Allow for Ava' }));

    await waitFor(() => {
      expect(asked).toHaveLength(2);
    });
    expect(sent).toEqual([
      {
        pattern: 'games.example',
        is_regex: false,
        note: '',
        group: '',
        access: { ...NOBODY, user_ids: [AVA] },
      },
    ]);
  });

  it('says when a wider name has to be allowed, and changes nothing if that is not wanted', async () => {
    serve([{ ...GAMES_BLOCKED, allow: NEW_FOR_GAMES }], {
      host: 'play.games.example',
    });
    let posted = false;
    server.use(
      http.post('/api/v1/allowlist', () => {
        posted = true;
        return saved();
      }),
    );
    show();
    await check();
    await userEvent.click(screen.getByRole('button', { name: 'Allow for Ava' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(
      'Games blocks all of games.example, so allowing only play.games.example would change nothing.',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(posted).toBe(false);
  });

  it('says when the rule it adds a child to is for a wider site than the one checked', async () => {
    serve(
      [
        answer({
          verdict: 'blocked',
          cause: cause('domain'),
          rule: rule('site', 4),
          allow: { how: 'site', id: 4, site: 'search.example', category: '' },
        }),
      ],
      { host: 'mail.search.example' },
    );
    const sent: unknown[] = [];
    server.use(
      http.get('/api/v1/domains/4', () => HttpResponse.json({ access: NOBODY })),
      http.put('/api/v1/domains/4/access', async ({ request }) => {
        sent.push(await request.json());
        return saved();
      }),
    );
    show();
    await check('mail.search.example');
    const button = () => screen.getByRole('button', { name: 'Allow for Ava' });
    await userEvent.click(button());
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Allow search.example for Ava?');
    expect(dialog).toHaveTextContent(
      'The rule is for all of search.example, so Ava can then open everything on it, not only mail.search.example.',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([]);

    await userEvent.click(button());
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Allow for Ava' }),
    );
    await waitFor(() => {
      expect(sent).toEqual([{ access: { ...NOBODY, user_ids: [AVA] } }]);
    });
  });

  const EXISTING = {
    is_global: false,
    user_ids: [6],
    group_ids: [2],
    device_ids: [7],
  };

  it.each([
    ['site', 'domains'],
    ['entry', 'allowlist'],
  ] as const)(
    'adding a child to an existing rule (%s) keeps everyone already on it',
    async (how, path) => {
      serve([{ ...GAMES_BLOCKED, allow: { how, id: 4, site: 'games.example', category: '' } }]);
      const sent: unknown[] = [];
      server.use(
        http.get(`/api/v1/${path}/4`, () => HttpResponse.json({ access: EXISTING })),
        http.put(`/api/v1/${path}/4/access`, async ({ request }) => {
          sent.push(await request.json());
          return saved();
        }),
      );
      show();
      await check();
      await userEvent.click(screen.getByRole('button', { name: 'Allow for Ava' }));
      if (how === 'entry') {
        const dialog = await screen.findByRole('dialog');
        await userEvent.click(within(dialog).getByRole('button', { name: 'Allow for Ava' }));
      }

      await waitFor(() => {
        expect(sent).toEqual([{ access: { ...EXISTING, user_ids: [6, AVA] } }]);
      });
    },
  );

  it('leads to the group that decides instead of changing it', async () => {
    serve([
      {
        ...GAMES_BLOCKED,
        allow: { how: 'group', id: 8, site: 'games.example', category: '' },
      },
    ]);
    show();
    await check();

    expect(screen.queryByRole('button', { name: /^Allow for/ })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the group' })).toHaveAttribute(
      'href',
      '/allowlist-groups/8',
    );
  });
});
