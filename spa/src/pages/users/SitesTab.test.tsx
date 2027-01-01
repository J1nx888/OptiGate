import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { TargetSite, SitesOf, UserDetail } from '@/api/endpoints/users';
import type { Paginated } from '@/api/types';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

const PER_PAGE = 50;
const ONLY_ALEX = { is_global: false, users: ['Alex'], groups: [], devices: [] };
const BY_NAME = { kind: 'assigned' } as const;

const site = (id: number, over: Partial<TargetSite & { type: 'site' }> = {}): TargetSite => ({
  type: 'site',
  id,
  pattern: `site${String(id)}\\.example`,
  pattern_display: `site${String(id)}.example`,
  is_regex: false,
  mode: 'splice',
  note: null,
  is_global: false,
  applies_to: ONLY_ALEX,
  page_count: 0,
  via: [BY_NAME],
  ...over,
});

/** The box's sites for the child; what each request asked for. */
function serveSites(sites: Partial<Record<SitesOf, TargetSite[]>>) {
  const asked: string[] = [];
  server.use(
    http.get('/api/v1/users/1/domains', ({ request }) => {
      const url = new URL(request.url);
      asked.push(url.search);
      const all = sites[url.searchParams.get('who') as SitesOf] ?? [];
      const page = Number(url.searchParams.get('page') ?? '1');
      return HttpResponse.json<Paginated<TargetSite>>({
        items: all.slice((page - 1) * PER_PAGE, page * PER_PAGE),
        page: {
          page,
          per_page: PER_PAGE,
          total: all.length,
          total_pages: Math.ceil(all.length / PER_PAGE) || 1,
          per_page_options: [25, PER_PAGE],
        },
      });
    }),
  );
  return asked;
}

function show(over: Partial<UserDetail> = {}, sites: Partial<Record<SitesOf, TargetSite[]>> = {}) {
  serveChild(detail(over));
  const asked = serveSites(sites);
  renderPage(<UserDetailPage />, { path: '/users/1?tab=sites', pattern: '/users/:userId' });
  return asked;
}

const open = async (what: string) => {
  await userEvent.click(await screen.findByRole('button', { name: `Change: ${what}` }));
};

const rowOf = async (text: string) => {
  const row = (await screen.findByText(text)).closest('li');
  if (!row) throw new Error(`no row for ${text}`);
  return row;
};

describe('Sites on a child page', () => {
  it('removes the child from a site that is theirs by name, after asking', async () => {
    const removed: string[] = [];
    show({}, { named: [site(3), site(4)] });
    server.use(
      http.delete('/api/v1/users/1/domains/:siteId', ({ params }) => {
        removed.push(String(params.siteId));
        serveSites({ named: [site(4)] });
        return notice('domains.take_off.done', 'Removed Alex from the site.');
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Remove site3.example' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(
      'Remove site3.example from Alex? It stays for anyone else who has it.',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));

    await waitFor(() => {
      expect(screen.queryByText('site3.example')).not.toBeInTheDocument();
    });
    expect(screen.getByText('site4.example')).toBeInTheDocument();
    expect(removed).toEqual(['3']);
  });

  it('opens a site that Remove would not take away, and says why', async () => {
    const onIpad = { kind: 'device', device_name: 'iPad' } as const;
    show(
      {},
      {
        named: [
          site(3, { via: [BY_NAME, onIpad], applies_to: { ...ONLY_ALEX, devices: ['iPad'] } }),
          site(4, {
            via: [onIpad],
            applies_to: { ...ONLY_ALEX, users: ['Ben'], devices: ['iPad'] },
          }),
          site(6, { via: [onIpad], applies_to: { ...ONLY_ALEX, users: [], devices: ['iPad'] } }),
          {
            type: 'always_allow',
            id: 5,
            pattern: 'school\\.example',
            pattern_display: 'school.example',
            is_regex: false,
            note: 'Homework',
            applies_to: ONLY_ALEX,
            via: [BY_NAME],
          },
        ],
      },
    );

    expect(await rowOf('site3.example')).toHaveTextContent(
      'For Alex, iPad.Also allowed on iPad by name, so it is changed on its own page.',
    );
    expect(await rowOf('site4.example')).toHaveTextContent('For Ben, iPad.Here only on iPad.');
    expect(await rowOf('site6.example')).toHaveTextContent(/Only iPad\.Open$/);
    expect(await rowOf('school.example')).toHaveTextContent('Homework');
    expect(await rowOf('school.example')).toHaveTextContent('Only Alex.');
    expect(screen.queryByRole('button', { name: /^Remove/ })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open site4.example' })).toHaveAttribute(
      'href',
      '/domains/4?from=user:1',
    );
    expect(screen.getByRole('link', { name: 'Open school.example' })).toHaveAttribute(
      'href',
      '/allowlist/5?from=user:1',
    );
  });

  it("counts everyone's sites, and lists them when asked, without Remove", async () => {
    show({}, { everyone: [site(8, { applies_to: { ...ONLY_ALEX, is_global: true } }), site(9)] });

    expect(await screen.findByText('2 sites everyone can open')).toBeInTheDocument();
    expect(screen.getByText(/A site without any rule opens too\./)).toBeInTheDocument();
    expect(screen.getByText('No site is allowed for Alex by name yet.')).toBeInTheDocument();
    expect(screen.queryByText('site8.example')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show' }));

    const everyones = within(await screen.findByRole('list', { name: 'Sites everyone can open' }));
    expect(everyones.getByRole('link', { name: 'Open site8.example' })).toBeInTheDocument();
    expect(everyones.queryByRole('button', { name: 'Remove site8.example' })).toBeNull();
  });

  it('turns the pages of a long list', async () => {
    const asked = show({}, { named: Array.from({ length: 60 }, (_, i) => site(i)) });

    await userEvent.click(await screen.findByRole('button', { name: /next page/i }));

    expect(await screen.findByText('site50.example')).toBeInTheDocument();
    expect(asked.some((query) => query.includes('who=named') && query.includes('page=2'))).toBe(
      true,
    );
  });

  it('adds a site for this child', async () => {
    const sent: unknown[] = [];
    show();
    server.use(
      http.post('/api/v1/domains', async ({ request }) => {
        sent.push(await request.json());
        serveSites({ named: [site(3)] });
        return notice('domains.add.done', 'Added site3.example.');
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    await userEvent.type(await screen.findByRole('textbox', { name: 'Site' }), 'site3.example');
    await userEvent.click(screen.getByRole('button', { name: 'Add site' }));

    expect(await screen.findByText('site3.example')).toBeInTheDocument();
    expect(sent).toEqual([
      expect.objectContaining({
        access: { is_global: false, user_ids: [1], group_ids: [], device_ids: [] },
      }),
    ]);
  });
});

describe('Shows, channels and safe search on a child page', () => {
  it('shows: picker of other shows wins over a URL; remove confirms', async () => {
    const sent: unknown[] = [];
    const removed: string[] = [];
    server.use(
      http.post('/api/v1/users/1/shows', async ({ request }) => {
        sent.push(await request.json());
        return notice('shows.approve.done', 'Approved Known.');
      }),
      http.delete('/api/v1/users/1/shows/:seriesId', ({ params }) => {
        removed.push(String(params.seriesId));
        return notice('shows.remove.done', 'Removed.');
      }),
    );
    show(
      detail({
        shows: [{ series_id: 'GMINE', series_name: 'Mine' }],
        other_approved_shows: [{ series_id: 'GKNOWN', series_name: 'Known' }],
      }),
    );
    expect(await screen.findByText('1 show')).toBeInTheDocument();
    await open('Crunchyroll');
    const shows = within(await rowOf('1 show'));
    expect(await shows.findByRole('link', { name: 'Mine' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/GMINE',
    );
    await userEvent.click(shows.getByRole('combobox', { name: /Already approved/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'Known' }));
    await userEvent.type(
      shows.getByLabelText('Paste a Crunchyroll link'),
      'https://www.crunchyroll.com/series/GX/x',
    );
    await userEvent.click(shows.getByRole('button', { name: 'Approve show' }));
    await waitFor(() => {
      expect(sent).toEqual([{ existing_series_id: 'GKNOWN' }]);
    });

    await userEvent.click(shows.getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Remove Mine?');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(removed).toEqual(['GMINE']);
    });
  });

  it('shows: a bad URL error lands on the URL field', async () => {
    server.use(
      http.post('/api/v1/users/1/shows', () =>
        HttpResponse.json(
          { error: { code: 'shows.bad_url', text: 'Not a series URL.', field: 'url' } },
          { status: 400 },
        ),
      ),
    );
    show(detail());
    await open('Crunchyroll');
    const shows = within(await rowOf('No shows'));
    await userEvent.type(shows.getByLabelText('Paste a Crunchyroll link'), 'x');
    await userEvent.click(shows.getByRole('button', { name: 'Approve show' }));
    expect(
      await shows.findByText(/doesn't look like a Crunchyroll series URL/),
    ).toBeInTheDocument();
  });

  it('safesearch: a choice made elsewhere meanwhile shows in the open form', async () => {
    serveChild(detail({ safesearch: { choice: 'inherit', household_enabled: false } }));
    serveSites({});
    const { queryClient } = renderPage(<UserDetailPage />, {
      path: '/users/1?tab=sites',
      pattern: '/users/:userId',
    });
    await open('Safe search');
    serveChild(detail({ safesearch: { choice: 'on', household_enabled: false } }));
    await act(() => queryClient.invalidateQueries());
    expect(await screen.findByRole('combobox', { name: 'Safe search' })).toHaveTextContent(
      'Always on',
    );
  });

  it('safesearch: shows the household state and saves a choice', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/users/1/safesearch', async ({ request }) => {
        sent.push(await request.json());
        return notice('users.safesearch.saved', 'SafeSearch setting saved.');
      }),
    );
    show(detail());
    await open('Safe search');
    const safesearch = within(await rowOf('Off for Alex, like everyone'));
    expect(
      safesearch.getByText('The household setting is off (Rules > Filters).'),
    ).toBeInTheDocument();
    await userEvent.click(safesearch.getByRole('combobox', { name: 'Safe search' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Always on' }));
    await userEvent.click(safesearch.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ safesearch: 'on' }]);
    });
    expect(await screen.findByText('SafeSearch setting saved.')).toBeInTheDocument();
  });

  it('YouTube live streams: why each is on, and on or off by name here (internal #310)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/integrations/youtube/people/1/live/:id', async ({ request, params }) => {
        sent.push([params.id, await request.json()]);
        return notice('youtube.person.live_on', 'On.');
      }),
    );
    show(
      detail({
        youtube_live: [
          { channel_id: 'UC1', title: 'Space Kids', live: null },
          { channel_id: 'UC2', title: 'Blender', live: 'person' },
          { channel_id: 'UC3', title: 'Nature', live: 'everyone' },
        ],
        youtube_search: { on: true, daily_limit: 10 },
      }),
    );
    const state = '3 channels, 10 searches a day, live streams on for 2 channels';
    expect(await screen.findByText(state)).toBeInTheDocument();
    await open('YouTube');
    const live = within(await rowOf(state));
    expect(
      live.getByRole('link', { name: 'Change channels and searches on the YouTube page' }),
    ).toHaveAttribute('href', '/integrations/youtube');
    expect(live.getByText('On for Alex')).toBeInTheDocument();
    expect(live.getByText('On for everyone who has it')).toBeInTheDocument();
    expect(live.getByText('Change on the YouTube page')).toBeInTheDocument();
    await userEvent.click(live.getByRole('button', { name: 'Turn on for Alex' }));
    await userEvent.click(live.getByRole('button', { name: 'Turn off for Alex' }));
    await waitFor(() => {
      expect(sent).toEqual([
        ['UC1', { on: true }],
        ['UC2', { on: false }],
      ]);
    });
  });

  it.each([
    [{ on: false, daily_limit: 10 }, 'No channels, no searches, live streams off'],
    [{ on: true, daily_limit: 0 }, 'No channels, no searches, live streams off'],
  ])('says so when YouTube has nothing for them yet', async (search, state) => {
    show({ youtube_live: [], youtube_search: search });
    expect(await screen.findByText(state)).toBeInTheDocument();
  });

  it('leaves YouTube out while it is off for them', async () => {
    show();
    await screen.findByText('No shows');
    expect(screen.queryByText('YouTube')).not.toBeInTheDocument();
  });

  it.each([
    ['inherit', true, 'On for Alex, like everyone'],
    ['on', false, 'Always on for Alex'],
    ['off', true, 'Always off for Alex'],
  ] as const)('safe search %s, the household %s: %s', async (choice, household, state) => {
    show({ safesearch: { choice, household_enabled: household } });
    expect(await screen.findByText(state)).toBeInTheDocument();
  });
});
