import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { Scope } from '@/api/endpoints/allowlist';
import type { DomainsResponse, SiteRow, TargetFilter } from '@/api/endpoints/domains';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { SitesTab } from './SitesTab';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

type OwnRule = Extract<SiteRow, { type: 'site' }>;

const NOBODY: Scope = { is_global: false, users: [], groups: [], devices: [] };
const EVERYONE: Scope = { ...NOBODY, is_global: true };
const ALEX: Scope = { ...NOBODY, users: ['Alex'] };

const row = (id: number, display: string, over: Partial<OwnRule> = {}): OwnRule => ({
  type: 'site',
  id,
  pattern: display.replace(/\./g, '\\.'),
  pattern_display: display,
  is_regex: false,
  mode: 'splice',
  is_global: false,
  note: null,
  applies_to: ALEX,
  page_count: 0,
  ...over,
});

const lookups: EntityLookups = {
  users: [
    { id: 5, label: 'Alex', username: 'kid1' },
    { id: 6, label: 'Ben', username: 'kid2' },
  ],
  groups: [{ id: 2, label: 'TVs', ignored: false }],
  devices: [{ id: 7, label: 'iPad', mac_address: 'aa:bb:cc:dd:ee:01' }],
};

function serve({
  items = [row(1, 'a.example'), row(2, 'b.example', { applies_to: EVERYONE, note: 'Shared' })],
  filter = null,
  total = items.length,
  groupNames = [],
  wait = 0,
}: {
  items?: SiteRow[];
  filter?: TargetFilter | null;
  total?: number;
  groupNames?: string[];
  /** How long the list takes to arrive. */
  wait?: number | 'infinite';
} = {}) {
  const requests: URLSearchParams[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/domains', async ({ request }) => {
      await delay(wait);
      const params = new URL(request.url).searchParams;
      requests.push(params);
      const body: DomainsResponse = {
        items,
        page: {
          page: Number(params.get('page') ?? '1'),
          per_page: 25,
          total,
          total_pages: Math.max(1, Math.ceil(total / 25)),
          per_page_options: [25, 50],
        },
        filter: params.get('target') || params.get('user_id') ? filter : null,
        any_exist: true,
        any_rules: items.some((item) => item.type === 'site'),
      };
      return HttpResponse.json(body);
    }),
    http.get('/api/v1/allowlist', () => HttpResponse.json({ group_names: groupNames })),
  );
  return requests;
}

function render(path = '/domains') {
  return renderWithRouter([{ path: '/domains', element: <SitesTab /> }], path);
}

const alexFilter: TargetFilter = { kind: 'user', id: 5, label: 'Alex', target: 'user:5' };
const benFilter: TargetFilter = { kind: 'user', id: 6, label: 'Ben', target: 'user:6' };

const addForm = () => within(screen.getByRole('form', { name: 'Add a site' }));

async function openAddForm() {
  await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
  return addForm();
}

/** Shows another person's sites; answers wait when the server is slow. */
async function pickPerson(name: string) {
  await userEvent.click(screen.getByRole('combobox', { name: 'Show sites for' }));
  await userEvent.click(await screen.findByRole('option', { name: `${name} (kid)` }));
}

/** Records what is added, by the endpoint that got it. */
function recordAdded() {
  const sent: [string, unknown][] = [];
  const record = (path: string) =>
    http.post(`/api/v1/${path}`, async ({ request }) => {
      sent.push([path, await request.json()]);
      return notice('domains.add.done', 'Added.');
    });
  server.use(record('domains'), record('allowlist'));
  return sent;
}

describe('SitesTab: filter', () => {
  it('picking a user sets ?target=user:<id>; "Show all" removes it', async () => {
    const requests = serve({ filter: alexFilter });
    const { router } = render();
    await screen.findByRole('heading', { name: 'Sites (2)' });
    await userEvent.click(screen.getByRole('combobox', { name: 'Show sites for' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Alex (kid)' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('?target=user%3A5');
    });
    expect(requests.at(-1)?.get('target')).toBe('user:5');
    const hint = await screen.findByText(/Sites for/);
    expect(hint).toHaveTextContent('Sites for Alex, and the ones for everyone.');
    // Only for a user filter: the approve-a-page card.
    expect(screen.getByRole('heading', { name: 'Allow one page for Alex' })).toBeInTheDocument();
    await userEvent.click(within(hint).getByRole('button', { name: 'Show all' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('');
    });
  });

  it('a classic ?user_id= link loads the same filtered list', async () => {
    const requests = serve({ filter: alexFilter });
    render('/domains?user_id=5');
    expect(await screen.findByText(/Sites for/)).toBeInTheDocument();
    expect(requests[0]?.get('target')).toBe('user:5');
  });

  it('the new domain form preselects the filtered person (D14-1)', async () => {
    serve({ filter: alexFilter });
    render('/domains?target=user:5');
    await screen.findByText(/Sites for/);
    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    const add = within(screen.getByRole('form', { name: 'Add a site' }));
    await waitFor(() => {
      expect(add.getByRole('button', { name: 'Alex' })).toBeInTheDocument(); // the tag
    });
  });
});

describe('SitesTab: list', () => {
  it('each row says what is allowed and for whom, and opens its own page', async () => {
    serve({
      items: [
        row(1, '^cdn[0-9]+\\.x$', { is_regex: true, mode: 'bump', page_count: 4 }),
        row(2, 'b.example', { applies_to: EVERYONE, note: 'Shared' }),
        row(3, 'c.example', { mode: 'bump', applies_to: NOBODY }),
        row(4, 'd.example', { mode: 'trusted', applies_to: { ...ALEX, is_global: true } }),
      ],
    });
    render();
    await screen.findByRole('heading', { name: 'Sites (4)' });
    const pages = screen.getByRole('row', { name: /cdn/ });
    expect(within(pages).getByText('regex')).toBeInTheDocument();
    expect(pages).toHaveTextContent('4 pages allowed, the rest blocked');
    expect(pages).toHaveTextContent('Alex');
    const whole = screen.getByRole('row', { name: /b\.example/ });
    expect(whole).toHaveTextContent('AllowedShared');
    expect(whole).toHaveTextContent('Everyone');
    expect(within(whole).getByRole('link', { name: 'Open b.example' })).toHaveAttribute(
      'href',
      '/domains/2',
    );
    const none = screen.getByRole('row', { name: /c\.example/ });
    expect(none).toHaveTextContent('Only the front page is allowed');
    expect(none).toHaveTextContent('No one yet');
    const unchecked = screen.getByRole('row', { name: /d\.example/ });
    expect(unchecked).toHaveTextContent('Open to everyone, never checked');
    expect(unchecked).toHaveTextContent(/Everyone/);
    expect(unchecked).not.toHaveTextContent('Alex');
    // Unfiltered and short: no page to allow for someone, no paging, and
    // nothing to tick until "Change several".
    expect(screen.queryByRole('heading', { name: /Allow one page/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /next page/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('always-allowed sites are in the same list, a group as one row with what the search found in it', async () => {
    serve({
      items: [
        {
          type: 'always_allow',
          id: 12,
          pattern: 'c',
          pattern_display: 'school.example',
          is_regex: false,
          note: null,
          applies_to: EVERYONE,
        },
        {
          type: 'always_allow_group',
          id: 3,
          name: 'Messenger Kids',
          site_count: 2,
          applies_to: ALEX,
          found: ['chat.example'],
        },
      ],
    });
    render('/domains?q=example');
    const school = await screen.findByRole('row', { name: /school\.example/ });
    expect(school).toHaveTextContent('Always allowed, except when the internet is off');
    expect(within(school).getByRole('link', { name: 'Open school.example' })).toHaveAttribute(
      'href',
      '/allowlist/12',
    );
    const group = screen.getByRole('row', { name: /Messenger Kids/ });
    expect(group).toHaveTextContent('Always allowed, except when the internet is off · 2 sites');
    expect(group).toHaveTextContent('Has chat.example');
    expect(within(group).getByRole('link', { name: 'Open Messenger Kids' })).toHaveAttribute(
      'href',
      '/allowlist-groups/3',
    );
  });

  it('"Change several" lists the sites with a rule of their own, and sends the ticked ids', async () => {
    const requests = serve();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/domains/bulk-delete', async ({ request }) => {
        sent.push(['delete', await request.json()]);
        return notice('domains.bulk_delete.done', 'Deleted.');
      }),
      http.post('/api/v1/domains/bulk-access', async ({ request }) => {
        sent.push(['access', await request.json()]);
        return notice('domains.bulk_access.done', 'Access updated.');
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Change several' }));
    await waitFor(() => {
      expect(requests.at(-1)?.get('only')).toBe('rules');
    });
    expect(screen.getByText(/open one to change it/)).toBeInTheDocument();
    const toolbar = within(screen.getByRole('toolbar'));
    expect(toolbar.getByRole('button', { name: 'Who it applies to' })).toBeDisabled();
    await userEvent.click(
      within(screen.getByRole('row', { name: /a\.example/ })).getByRole('checkbox'),
    );
    expect(toolbar.getByText('1 ticked')).toBeInTheDocument();
    await userEvent.click(toolbar.getByRole('button', { name: 'Who it applies to' }));
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Everyone' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply to 1' }));
    await waitFor(() => {
      expect(sent).toEqual([
        [
          'access',
          { ids: [1], access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] } },
        ],
      ]);
    });
    // Applying cleared the ticks, so there is nobody to choose for.
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /^Apply to/ })).not.toBeInTheDocument();
    });

    await userEvent.click(
      within(screen.getByRole('row', { name: /b\.example/ })).getByRole('checkbox'),
    );
    await userEvent.click(toolbar.getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete the ticked one? This cannot be undone.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(sent[1]).toEqual(['delete', { ids: [2] }]);
    });

    await userEvent.click(await screen.findByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('toolbar')).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('"Change several" is offered only when there is a rule to change', async () => {
    serve({
      items: [
        {
          type: 'always_allow',
          id: 12,
          pattern: 'c',
          pattern_display: 'school.example',
          is_regex: false,
          note: null,
          applies_to: EVERYONE,
        },
      ],
    });
    render();
    await screen.findByRole('row', { name: /school\.example/ });
    expect(screen.queryByRole('button', { name: 'Change several' })).not.toBeInTheDocument();
  });

  it('search sets q and resets the page', async () => {
    const requests = serve({ total: 60 });
    const { router } = render('/domains?page=2');
    await screen.findByRole('heading', { name: 'Sites (60)' });
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search sites…' }), 'cdn{Enter}');
    await waitFor(() => {
      expect(router.state.location.search).toBe('?q=cdn');
    });
    expect(requests.at(-1)?.get('q')).toBe('cdn');
  });

  it('pagination asks for the next page', async () => {
    const requests = serve({ total: 60 });
    render();
    await screen.findByRole('heading', { name: 'Sites (60)' });
    const [next] = screen.getAllByRole('button', { name: /next page/i });
    if (!next) throw new Error('no pagination');
    await userEvent.click(next);
    await waitFor(() => {
      expect(requests.at(-1)?.get('page')).toBe('2');
    });
  });

  it('a URL pasted as a pattern shows the server error under the field', async () => {
    serve();
    server.use(
      http.post('/api/v1/domains', () =>
        HttpResponse.json(
          {
            error: {
              code: 'patterns.looks_like_url',
              text: 'That looks like a URL, not a domain.',
              field: 'pattern',
            },
          },
          { status: 400 },
        ),
      ),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    const add = within(screen.getByRole('form', { name: 'Add a site' }));
    await userEvent.type(add.getByLabelText('Site'), 'https://x.example/page');
    await userEvent.click(add.getByRole('button', { name: 'Add site' }));
    expect(await add.findByText(/That looks like a web address/)).toBeInTheDocument();
  });

  it('a site can be open to everyone and never checked, and says that picking people blocks nobody', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/domains', async ({ request }) => {
        sent.push(await request.json());
        return notice('domains.add.done', 'Added.');
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    const add = within(screen.getByRole('form', { name: 'Add a site' }));
    expect(add.queryByText(/This rule blocks nobody/)).not.toBeInTheDocument();

    await userEvent.type(add.getByLabelText('Site'), 'video.example');
    await userEvent.click(screen.getByRole('radio', { name: 'Open to everyone, never checked' }));
    expect(add.queryByRole('combobox', { name: 'What is allowed' })).not.toBeInTheDocument();
    expect(
      add.getByText(
        'This rule blocks nobody, whoever you pick. The people you pick can also open the site when one of their blocked categories lists it.',
      ),
    ).toBeInTheDocument();

    await userEvent.click(add.getByRole('button', { name: 'Add site' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          pattern: 'video.example',
          is_regex: false,
          mode: 'trusted',
          note: '',
          access: { is_global: false, user_ids: [], group_ids: [], device_ids: [] },
        },
      ]);
    });
  });

  it('adding sends the form and folds it away', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/domains', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(
          {
            notice: {
              code: 'domains.add.done',
              text: 'Added.',
              params: { pattern: 'x' },
              level: 'success',
            },
          },
          { status: 201 },
        );
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    const add = within(screen.getByRole('form', { name: 'Add a site' }));
    await userEvent.type(add.getByLabelText('Site'), '*.example.com');
    await userEvent.click(add.getByRole('combobox', { name: 'What is allowed' }));
    await userEvent.click(
      await screen.findByRole('option', { name: 'Only some pages (checked by page)' }),
    );
    await userEvent.type(add.getByLabelText('Note (optional)'), 'n');
    await userEvent.click(add.getByRole('button', { name: 'Add site' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          pattern: '*.example.com',
          is_regex: false,
          mode: 'bump',
          note: 'n',
          access: { is_global: false, user_ids: [], group_ids: [], device_ids: [] },
        },
      ]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a site' })).toBeNull();
    });
  });

  it('a site can be always allowed instead, in a group that exists', async () => {
    serve({ groupNames: ['Messenger Kids'] });
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/allowlist', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json(
          { notice: { code: 'allowlist.add.done', text: 'Added.', params: {}, level: 'success' } },
          { status: 201 },
        );
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a site' }));
    await userEvent.click(
      screen.getByRole('radio', { name: 'Always allowed, except when the internet is off' }),
    );
    const add = within(screen.getByRole('form', { name: 'Add a site' }));
    await userEvent.type(add.getByLabelText('Site'), 'd.example');
    await userEvent.type(add.getByRole('combobox', { name: 'Group (optional)' }), 'Mess');
    await userEvent.click(await screen.findByRole('option', { name: 'Messenger Kids' }));
    await userEvent.click(add.getByRole('button', { name: 'Add site' }));
    await waitFor(() => {
      expect(sent).toEqual([
        {
          pattern: 'd.example',
          is_regex: false,
          note: '',
          group: 'Messenger Kids',
          access: { is_global: false, user_ids: [], group_ids: [], device_ids: [] },
        },
      ]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a site' })).toBeNull();
    });
  });
});

const ALWAYS = 'Always allowed, except when the internet is off';
const CHECKED = 'Allowed for the people you pick, blocked for everyone else';
const UNCHECKED = 'Open to everyone, never checked';

const pickedTag = (name: string) => addForm().queryByRole('button', { name });

describe('SitesTab: the add form', () => {
  it.each([
    [CHECKED, 'domains'],
    [ALWAYS, 'allowlist'],
  ])(
    'the site is for the person picked last, before their rows arrive, and what is typed stays (%s)',
    async (how, path) => {
      serve({ filter: alexFilter });
      const sent = recordAdded();
      render('/domains?target=user:5');
      const add = await openAddForm();
      await userEvent.click(screen.getByRole('radio', { name: how }));
      await userEvent.type(add.getByLabelText('Site'), 'games.example');
      await userEvent.type(add.getByLabelText('Note (optional)'), 'for school');
      expect(pickedTag('Alex')).toBeInTheDocument();

      serve({ filter: benFilter, wait: 'infinite' });
      await pickPerson('Ben');

      expect(screen.getByText(/Sites for/)).toHaveTextContent('Sites for Alex');
      expect(pickedTag('Ben')).toBeInTheDocument();
      expect(pickedTag('Alex')).not.toBeInTheDocument();
      expect(addForm().getByLabelText('Site')).toHaveValue('games.example');

      await userEvent.click(addForm().getByRole('button', { name: 'Add site' }));
      await waitFor(() => {
        expect(sent).toHaveLength(1);
      });
      expect(sent[0]).toEqual([
        path,
        expect.objectContaining({
          pattern: 'games.example',
          note: 'for school',
          access: { is_global: false, user_ids: [6], group_ids: [], device_ids: [] },
        }),
      ]);
    },
  );

  it('people picked by hand stay when the list changes, and the form says they are others', async () => {
    serve({ filter: alexFilter });
    render('/domains?target=user:5');
    const add = await openAddForm();
    const others = "The list below is for someone who isn't picked here.";
    await userEvent.click(add.getByRole('combobox', { name: 'Devices' }));
    await userEvent.click(await screen.findByRole('option', { name: 'iPad' }));
    expect(add.queryByText(others)).not.toBeInTheDocument();

    serve({ filter: benFilter });
    await pickPerson('Ben');
    await screen.findByText(
      (_text, element) =>
        element?.textContent === 'Sites for Ben, and the ones for everyone. Show all',
    );

    expect(pickedTag('Alex')).toBeInTheDocument();
    expect(pickedTag('iPad')).toBeInTheDocument();
    expect(pickedTag('Ben')).not.toBeInTheDocument();
    expect(addForm().getByText(others)).toBeInTheDocument();

    await userEvent.click(addForm().getByRole('checkbox', { name: 'Everyone' }));
    expect(addForm().queryByText(others)).not.toBeInTheDocument();
  });

  it('keeps what is filled in while the way to allow it changes, and sends each only what it takes', async () => {
    serve({ groupNames: ['Messenger Kids'] });
    const sent = recordAdded();
    render();
    const add = await openAddForm();
    const choose = (name: string) => userEvent.click(screen.getByRole('radio', { name }));
    await userEvent.type(add.getByLabelText('Site'), 'chat.example');
    await userEvent.type(add.getByLabelText('Note (optional)'), 'n');
    await userEvent.click(add.getByRole('combobox', { name: 'What is allowed' }));
    await userEvent.click(
      await screen.findByRole('option', { name: 'Only some pages (checked by page)' }),
    );
    await userEvent.click(add.getByRole('checkbox', { name: 'Everyone' }));

    await choose(ALWAYS);
    expect(addForm().getByLabelText('Site')).toHaveValue('chat.example');
    expect(addForm().getByLabelText('Note (optional)')).toHaveValue('n');
    expect(addForm().getByRole('checkbox', { name: 'Everyone' })).toBeChecked();
    await userEvent.type(
      addForm().getByRole('combobox', { name: 'Group (optional)' }),
      'Messenger Kids',
    );
    await choose(UNCHECKED);
    await choose(CHECKED);
    expect(addForm().getByRole('combobox', { name: 'What is allowed' })).toHaveTextContent(
      'Only some pages (checked by page)',
    );
    await choose(ALWAYS);
    await userEvent.click(addForm().getByRole('button', { name: 'Add site' }));

    const shared = {
      pattern: 'chat.example',
      is_regex: false,
      note: 'n',
      access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
    };
    await waitFor(() => {
      expect(sent).toEqual([['allowlist', { ...shared, group: 'Messenger Kids' }]]);
    });

    // Added, so the next one starts empty.
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a site' })).toBeNull();
    });
    const next = await openAddForm();
    expect(screen.getByRole('radio', { name: CHECKED })).toBeChecked();
    expect(next.getByLabelText('Site')).toHaveValue('');
    expect(next.getByLabelText('Note (optional)')).toHaveValue('');
    expect(next.getByRole('checkbox', { name: 'Everyone' })).not.toBeChecked();
    await userEvent.type(next.getByLabelText('Site'), 'chat.example');
    await userEvent.click(next.getByRole('button', { name: 'Add site' }));
    await waitFor(() => {
      expect(sent[1]).toEqual([
        'domains',
        { ...shared, note: '', mode: 'splice', access: { ...shared.access, is_global: false } },
      ]);
    });
  });

  it.each([
    ['patterns.looks_like_url', 'pattern', 'Site', /That looks like a web address/],
    ['validation.too_long', 'group', 'Group (optional)', /too long/i],
  ])(
    'a refusal of an always-allowed site (%s) shows under its own field',
    async (code, field, label, text) => {
      serve();
      server.use(
        http.post('/api/v1/allowlist', () =>
          HttpResponse.json(
            { error: { code, text: 'x', params: { field }, field } },
            { status: 400 },
          ),
        ),
      );
      render();
      const add = await openAddForm();
      await userEvent.type(add.getByLabelText('Site'), 'https://x.example/page');
      await userEvent.click(screen.getByRole('radio', { name: ALWAYS }));
      await userEvent.click(addForm().getByRole('button', { name: 'Add site' }));

      expect(await addForm().findByText(text)).toBeInTheDocument();
      const input = addForm().getByRole(field === 'group' ? 'combobox' : 'textbox', {
        name: label,
      });
      expect(input).toBeInvalid();
      expect(input).toHaveAccessibleDescription(text);

      // It was about always allowing it, which is no longer asked for.
      await userEvent.click(screen.getByRole('radio', { name: CHECKED }));
      expect(addForm().queryByText(text)).not.toBeInTheDocument();
      expect(addForm().getByLabelText('Site')).toHaveValue('https://x.example/page');
    },
  );
});

describe('SitesTab: allow one page', () => {
  const PAGE = 'https://comics.example/one';
  const refusal = (code: string) =>
    HttpResponse.json(
      { error: { code, text: 'x', params: { host: 'comics.example', name: 'Alex' } } },
      { status: 409 },
    );

  /** Adds PAGE for Alex; `answer` says what the server does with each request. */
  async function allowOnePage(answer: (newRule: boolean) => Response) {
    serve({ filter: alexFilter });
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/domains/approve-page', async ({ request }) => {
        const body = (await request.json()) as { new_rule: boolean };
        sent.push(body);
        return answer(body.new_rule);
      }),
    );
    render('/domains?target=user:5');
    const form = within(await screen.findByRole('form', { name: 'Allow this page' }));
    await userEvent.type(form.getByLabelText('Page address'), PAGE);
    await userEvent.click(form.getByRole('button', { name: 'Allow this page' }));
    return { sent, address: form.getByLabelText('Page address') };
  }

  const added = () => notice('domains.approve_page.done', 'Approved.');
  const body = (new_rule: boolean) => ({ user_id: 5, url: PAGE, new_rule });

  it('is added without a question to a site that has a rule', async () => {
    const { sent, address } = await allowOnePage(added);
    await waitFor(() => {
      expect(address).toHaveValue('');
    });
    expect(sent).toEqual([body(false)]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('asks first, for a site with no rule, saying what the new one blocks', async () => {
    const { sent, address } = await allowOnePage((newRule) =>
      newRule ? added() : refusal('domains.approve_page.no_rule'),
    );
    const dialog = within(await screen.findByRole('dialog', { name: /^Block the rest of comics/ }));
    expect(
      dialog.getByText('comics.example has no rule yet, so allowing one page makes one:'),
    ).toBeInTheDocument();
    expect(dialog.getAllByRole('listitem').map((point) => point.textContent)).toEqual([
      'Alex can open only the pages you allow there. The rest is blocked.',
      'Everyone else is blocked from the whole site, unless you add them to its rule.',
    ]);
    await userEvent.click(dialog.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([body(false)]);
    expect(address).toHaveValue(PAGE);

    await userEvent.click(screen.getByRole('button', { name: 'Allow this page' }));
    await userEvent.click(
      await screen.findByRole('button', { name: 'Allow the page, block the rest' }),
    );
    await waitFor(() => {
      expect(address).toHaveValue('');
    });
    expect(sent).toEqual([body(false), body(false), body(true)]);
  });

  it('says nothing was changed when the site got a rule while the question was open', async () => {
    const { address } = await allowOnePage((newRule) =>
      refusal(`domains.approve_page.${newRule ? 'has_rule' : 'no_rule'}`),
    );
    await userEvent.click(
      await screen.findByRole('button', { name: 'Allow the page, block the rest' }),
    );

    expect(await screen.findByText(/so nothing was changed\. Try again/)).toBeInTheDocument();
    expect(address).toHaveValue(PAGE);
  });
});
