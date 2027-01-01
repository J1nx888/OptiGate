import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { Scope } from '@/api/endpoints/allowlist';
import type {
  CategoriesResponse,
  CategoryListRow,
  LookupResponse,
} from '@/api/endpoints/categories';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { findFold, fold, unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { CategoriesTab } from './CategoriesTab';

/** A response the test releases once it has seen the pending state. */
function gate() {
  let resolve: (() => void) | undefined;
  const released = new Promise<void>((r) => {
    resolve = r;
  });
  return {
    released,
    release: () => {
      resolve?.();
    },
  };
}

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const NOBODY: Scope = { is_global: false, users: [], groups: [], devices: [] };
const EVERYONE: Scope = { ...NOBODY, is_global: true };
const AVA: Scope = { ...NOBODY, users: ['Ava'] };
const BEN: Scope = { ...NOBODY, users: ['Ben'] };

const row = (id: number, name: string, over: Partial<CategoryListRow> = {}): CategoryListRow => ({
  id,
  name,
  domain_count: 3,
  is_global: false,
  subscription_url: null,
  last_synced_at: null,
  service_id: null,
  service_enabled: true,
  applies_to: NOBODY,
  schedules: [],
  ...over,
});

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Alex', username: 'kid1' }],
  groups: [],
  devices: [],
};

function serve(over: Partial<CategoriesResponse> = {}) {
  const lookupRequests: string[] = [];
  const body: CategoriesResponse = {
    items: [row(1, 'Gambling'), row(2, 'Social Media')],
    max_scoped: 5000,
    catalog: [{ slug: 'category-games', label: 'Gaming', url: 'https://raw.example/games.txt' }],
    show_region_specific: false,
    ...over,
  };
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/categories', () => HttpResponse.json(body)),
    http.get('/api/v1/categories/lookup', ({ request }) => {
      const domain = new URL(request.url).searchParams.get('domain') ?? '';
      lookupRequests.push(domain);
      const result: LookupResponse = {
        domain,
        results:
          domain === 'facebook.com'
            ? [
                {
                  category: { id: 2, name: 'Social Media' },
                  pattern: 'facebook\\.com',
                  pattern_display: 'facebook.com',
                  is_regex: false,
                  overridden: true,
                },
              ]
            : [],
      };
      return HttpResponse.json(result);
    }),
  );
  return { lookupRequests };
}

function render(path = '/categories') {
  return renderWithRouter([{ path: '/categories', element: <CategoriesTab /> }], path);
}

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

describe('CategoriesTab: list', () => {
  it('each row says when it is blocked and for whom', async () => {
    const school = (applies_to: Scope) => ({ id: 1, name: 'School', applies_to });
    serve({
      items: [
        row(1, 'Adult', { applies_to: EVERYONE, schedules: [school(AVA)] }),
        row(2, 'Social', { schedules: [school(AVA)] }),
        row(3, 'Games', { applies_to: BEN, schedules: [school(AVA)] }),
        row(4, 'Video', { applies_to: AVA, schedules: [school(AVA)] }),
        row(5, 'News'),
        row(6, 'Shops', { applies_to: AVA, domain_count: 0 }),
      ],
    });
    render();
    await screen.findByRole('heading', { name: 'Categories (6)' });
    const cells = (name: string) =>
      within(screen.getByRole('row', { name: new RegExp(`^${name}`) }))
        .getAllByRole('cell')
        .slice(0, 2)
        .map((cell) => cell.textContent);
    // Blocked for everyone at all times: the schedule adds nothing.
    expect(cells('Adult')).toEqual(['AdultAlways blocked', 'Everyone']);
    expect(cells('Social')).toEqual(['SocialBlocked during School', 'Ava']);
    expect(cells('Games')).toEqual([
      'GamesAlways blocked for Ben. Blocked during School for Ava',
      'Ben, Ava',
    ]);
    expect(cells('Video')).toEqual(['VideoAlways blocked. Blocked during School', 'Ava']);
    expect(cells('News')).toEqual(['NewsNot blocked yet', 'No one yet']);
    expect(cells('Shops')).toEqual(['ShopsAlways blocked. No sites in it yet', 'Ava']);
    expect(screen.getByRole('link', { name: 'Open Adult' })).toHaveAttribute(
      'href',
      '/categories/1',
    );
  });

  it('a service that is turned off blocks no one', async () => {
    serve({
      items: [
        row(1, 'Chat', { service_id: 'chat', applies_to: EVERYONE }),
        row(2, 'Video', { service_id: 'video', service_enabled: false, applies_to: AVA }),
      ],
    });
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    expect(screen.getByRole('row', { name: /Chat/ })).toHaveTextContent('Always blocked');
    const video = screen.getByRole('row', { name: /Video/ });
    expect(video).toHaveTextContent('Off');
    expect(video).toHaveTextContent('No one yet');
  });

  it('no refresh card when no category has a subscription', async () => {
    serve();
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    expect(screen.queryByRole('heading', { name: /^Update the lists/ })).toBeNull();
  });

  it('the name filter hides rows locally and never runs the domain lookup', async () => {
    const { lookupRequests } = serve();
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.type(
      screen.getByRole('searchbox', { name: 'Search categories…' }),
      'facebook.com',
    );
    expect(screen.queryByRole('row', { name: /Gambling/ })).toBeNull();
    expect(screen.queryByRole('row', { name: /Social Media/ })).toBeNull();
    expect(lookupRequests).toEqual([]);
  });

  it('bulk sync shows a pending state and sends the checked ids', async () => {
    serve();
    const sent: unknown[] = [];
    // The response waits until the test has seen the pending state.
    const { released, release } = gate();
    server.use(
      http.post('/api/v1/categories/bulk-sync', async ({ request }) => {
        sent.push(await request.json());
        await released;
        return notice('categories.bulk_sync.done', 'Synced.');
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Change several' }));
    await userEvent.click(
      within(screen.getByRole('row', { name: /Gambling/ })).getByRole('checkbox'),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Update from their lists' }));
    expect(await screen.findByRole('button', { name: 'Updating…' })).toBeDisabled();
    release();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Update from their lists' })).toBeInTheDocument();
    });
    expect(sent).toEqual([{ ids: [1] }]);
  });

  it('deleting several shows a spinner and "Deleting…" until it is done', async () => {
    serve();
    const { released, release } = gate();
    server.use(
      http.post('/api/v1/categories/bulk-delete', async () => {
        await released;
        return notice('categories.bulk_delete.done', 'Deleted.');
      }),
    );
    const { queryClient } = render();
    queryClient.setQueryData(scheduleKeys.list(), {});
    await userEvent.click(await screen.findByRole('button', { name: 'Change several' }));
    for (const box of screen.getAllByRole('checkbox', { name: /^Select row/ })) {
      await userEvent.click(box);
    }
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete the 2 ticked ones? This cannot be undone.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    const busy = await screen.findByRole('button', { name: 'Deleting…' });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute('aria-busy', 'true');
    release();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Delete' })).toBeDisabled(); // nothing ticked
    });
    // A schedule names its categories and counts them.
    expect(queryClient.getQueryState(scheduleKeys.list())?.isInvalidated).toBe(true);
  });

  it('bulk access uses the block selector and sends ids + access', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/categories/bulk-access', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.bulk_access.done', 'Access updated.');
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: 'Change several' }));
    await userEvent.click(
      within(screen.getByRole('row', { name: /Social Media/ })).getByRole('checkbox'),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Who it applies to' }));
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Block for Everyone' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply to 1' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { ids: [2], access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] } },
      ]);
    });
  });
});

describe('CategoriesTab: add', () => {
  it('picking a catalog entry fills the name and URL, then adding sends both', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/categories', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.add.done_synced', 'Added.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a category' }));
    const add = card('Categories (2)');
    await userEvent.click(add.getByRole('combobox', { name: 'Add from catalog' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Gaming' }));
    expect(add.getByRole('textbox', { name: 'Name' })).toHaveValue('Gaming');
    expect(add.getByRole('textbox', { name: 'List address (optional)' })).toHaveValue(
      'https://raw.example/games.txt',
    );
    expect(add.getByText(/Lists for one region/)).toBeInTheDocument();
    expect(add.getByText(/must be a plain list of sites, not a web page/)).toBeInTheDocument();
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    await waitFor(() => {
      expect(sent).toEqual([{ name: 'Gaming', subscription_url: 'https://raw.example/games.txt' }]);
    });
    // Added: the form folds away again.
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a category' })).toBeNull();
    });
  });

  it('adding a subscription says the list is downloading until it is done', async () => {
    serve();
    const { released, release } = gate();
    server.use(
      http.post('/api/v1/categories', async () => {
        await released;
        return notice('categories.add.done_synced', 'Added.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a category' }));
    const add = card('Categories (2)');
    await userEvent.type(add.getByRole('textbox', { name: 'Name' }), 'Ads All');
    await userEvent.type(
      add.getByRole('textbox', { name: 'List address (optional)' }),
      'https://lists.example/ads.txt',
    );
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    const busy = await add.findByRole('button', { name: 'Adding…' });
    expect(busy).toBeDisabled();
    expect(within(busy).getByRole('progressbar', { hidden: true })).toBeInTheDocument();
    expect(add.getByRole('status')).toHaveTextContent('a large list can take a minute or two');
    release();
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a category' })).toBeNull();
    });
  });

  it('a field error from the server lands on the URL field', async () => {
    serve();
    server.use(
      http.post('/api/v1/categories', () =>
        HttpResponse.json(
          {
            error: {
              code: 'categories.url.private',
              text: "That URL points at a private/internal address, which isn't allowed for a subscription URL.",
              params: {},
              field: 'subscription_url',
            },
          },
          { status: 400 },
        ),
      ),
    );
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(screen.getByRole('button', { name: 'Add a category' }));
    const add = card('Categories (2)');
    await userEvent.type(add.getByRole('textbox', { name: 'Name' }), 'X');
    await userEvent.type(
      add.getByRole('textbox', { name: 'List address (optional)' }),
      'http://10.0.0.1/',
    );
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    expect(await add.findByText(/points inside a private network/)).toBeInTheDocument();
  });
});

describe('CategoriesTab: domain lookup', () => {
  it('writes ?domain=, shows "Searching…", then the matches with the override chip', async () => {
    serve();
    const { released, release } = gate();
    server.use(
      http.get('/api/v1/categories/lookup', async ({ request }) => {
        await released;
        const domain = new URL(request.url).searchParams.get('domain') ?? '';
        const body: LookupResponse = {
          domain,
          results: [
            {
              category: { id: 2, name: 'Social Media' },
              pattern: 'facebook\\.com',
              pattern_display: 'facebook.com',
              is_regex: false,
              overridden: true,
            },
          ],
        };
        return HttpResponse.json(body);
      }),
    );
    const { router } = render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(screen.getByRole('button', { name: /^Find a site in the categories/ }));
    const lookup = fold('Find a site in the categories');
    await userEvent.type(lookup.getByRole('textbox', { name: 'Site' }), 'm.facebook.com');
    await userEvent.click(lookup.getByRole('button', { name: 'Search' }));
    expect(await lookup.findByRole('button', { name: 'Searching…' })).toBeDisabled();
    release();
    await waitFor(() => {
      expect(router.state.location.search).toBe('?domain=m.facebook.com');
    });
    const results = await lookup.findByRole('list', {
      name: 'Categories listing m.facebook.com',
    });
    expect(within(results).getByRole('link', { name: 'Social Media' })).toHaveAttribute(
      'href',
      '/categories/2',
    );
    expect(within(results).getByText('not blocked by it')).toBeInTheDocument();
  });

  it('a bookmarked ?domain= runs on load and says when nothing lists it', async () => {
    const { lookupRequests } = serve();
    render('/categories?domain=nothing.example');
    expect(await screen.findByText(/No category lists/)).toHaveTextContent(
      'No category lists nothing.example.',
    );
    expect(lookupRequests).toEqual(['nothing.example']);
  });
});

describe('CategoriesTab: a lookup that goes wrong, and Back', () => {
  it('says why there is no answer', async () => {
    serve();
    server.use(
      http.get('/api/v1/categories/lookup', () =>
        HttpResponse.json(
          { error: { code: 'kids.check.not_a_site', text: 'x', params: {}, field: 'site' } },
          { status: 400 },
        ),
      ),
    );
    render('/categories?domain=social+media');
    const lookup = await findFold('Find a site in the categories');
    expect(await lookup.findByRole('alert')).toHaveTextContent(
      "That doesn't look like a site address.",
    );
  });

  it('the box follows Back', async () => {
    serve();
    const { router } = render('/categories?domain=facebook.com');
    const lookup = await findFold('Find a site in the categories');
    await userEvent.clear(lookup.getByRole('textbox', { name: 'Site' }));
    await userEvent.type(lookup.getByRole('textbox', { name: 'Site' }), 'other.example{Enter}');
    await lookup.findByText(/No category lists/);
    await act(() => router.navigate(-1));
    await lookup.findByRole('list', { name: 'Categories listing facebook.com' });
    expect(lookup.getByRole('textbox', { name: 'Site' })).toHaveValue('facebook.com');
  });
});

describe('CategoriesTab: the catalog', () => {
  it('updating the lists keeps a tick that is not saved yet', async () => {
    unfoldAll();
    serve();
    let lastSynced = '2026-10-01T12:00:00Z';
    server.use(
      http.get('/api/v1/settings', () =>
        HttpResponse.json({
          catalog: { show_region_specific_categories: false, last_synced_at: lastSynced },
        }),
      ),
      http.post('/api/v1/settings/category-catalog/refresh', () => {
        lastSynced = '2026-10-02T12:00:00Z';
        return notice('settings.catalog.refreshed', 'Updated.');
      }),
    );
    render();
    const catalog = await findFold('Ready-made lists');
    await userEvent.click(await catalog.findByRole('checkbox', { name: /for one region/ }));
    await userEvent.click(catalog.getByRole('button', { name: 'Update now' }));
    await screen.findByText(/10\/02\/2026/);
    expect(catalog.getByRole('checkbox', { name: /for one region/ })).toBeChecked();
  });

  it('saving which entries it offers sends the choice', async () => {
    unfoldAll();
    serve();
    const sent: unknown[] = [];
    server.use(
      http.get('/api/v1/settings', () =>
        HttpResponse.json({
          catalog: { show_region_specific_categories: false, last_synced_at: null },
        }),
      ),
      http.put('/api/v1/settings/category-catalog', async ({ request }) => {
        sent.push(await request.json());
        return notice('settings.catalog.saved', 'Saved.');
      }),
    );
    render();
    const catalog = await findFold('Ready-made lists');
    expect(
      await screen.findByRole('heading', { name: /Using the lists that came with OptiGate/ }),
    ).toBeVisible();
    await userEvent.click(await catalog.findByRole('checkbox', { name: /for one region/ }));
    await userEvent.click(catalog.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ show_region_specific_categories: true }]);
    });
  });
});
