import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CategoriesResponse, CategoryRow, LookupResponse } from '@/api/endpoints/categories';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { CategoriesPage } from './CategoriesPage';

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

const row = (id: number, name: string, over: Partial<CategoryRow> = {}): CategoryRow => ({
  id,
  name,
  domain_count: 3,
  is_global: false,
  subscription_url: null,
  last_synced_at: null,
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
  return renderWithRouter([{ path: '/categories', element: <CategoriesPage /> }], path);
}

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

describe('CategoriesPage — list', () => {
  it('rows, the everyone-only chip, last synced text, and no refresh card without URLs', async () => {
    serve({
      items: [
        row(1, 'Huge', { domain_count: 9000, is_global: true, subscription_url: 'https://x' }),
        row(2, 'Manual'),
      ],
    });
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    const huge = screen.getByRole('row', { name: /Huge/ });
    expect(within(huge).getByText('everyone-only')).toBeInTheDocument();
    expect(huge).toHaveTextContent('Everyone');
    expect(huge).toHaveTextContent('Never');
    expect(screen.getByRole('row', { name: /Manual/ })).toHaveTextContent('Manual only');
    expect(screen.getByRole('heading', { name: 'Refresh subscriptions' })).toBeInTheDocument();
  });

  it('no refresh card when no category has a subscription', async () => {
    serve();
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    expect(screen.queryByRole('heading', { name: 'Refresh subscriptions' })).toBeNull();
  });

  it('the name filter hides rows locally and never runs the domain lookup', async () => {
    const { lookupRequests } = serve();
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.type(
      screen.getByRole('searchbox', { name: 'Filter by category name…' }),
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
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(
      within(screen.getByRole('row', { name: /Gambling/ })).getByRole('checkbox'),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Sync' }));
    expect(await screen.findByRole('button', { name: 'Syncing…' })).toBeDisabled();
    release();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Sync' })).toBeInTheDocument();
    });
    expect(sent).toEqual([{ ids: [1] }]);
  });

  it('deleting shows a spinner and "Deleting…" on that row and on bulk delete', async () => {
    serve();
    const { released, release } = gate();
    server.use(
      http.delete('/api/v1/categories/1', async () => {
        await released;
        return notice('categories.delete.done', 'Deleted.');
      }),
      http.post('/api/v1/categories/bulk-delete', async () => {
        await released;
        return notice('categories.bulk_delete.done', 'Deleted.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Categories (2)' });
    const gambling = screen.getByRole('row', { name: /Gambling/ });
    await userEvent.click(within(gambling).getByRole('button', { name: 'Delete' }));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }),
    );
    const busy = await within(gambling).findByRole('button', { name: 'Deleting…' });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute('aria-busy', 'true');
    expect(within(busy).getByRole('progressbar')).toBeInTheDocument();
    // Only the row being deleted is busy.
    expect(
      within(screen.getByRole('row', { name: /Social Media/ })).getByRole('button', {
        name: 'Delete',
      }),
    ).toBeEnabled();
    release();
    await waitFor(() => {
      expect(within(gambling).getByRole('button', { name: 'Delete' })).toBeEnabled();
    });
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
    await screen.findByRole('heading', { name: 'Categories (2)' });
    await userEvent.click(
      within(screen.getByRole('row', { name: /Social Media/ })).getByRole('checkbox'),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Manage access' }));
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Block for Everyone' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply to checked categories' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { ids: [2], access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] } },
      ]);
    });
  });
});

describe('CategoriesPage — add', () => {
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
    const add = card('Add a category');
    await userEvent.click(add.getByRole('combobox', { name: 'Add from catalog' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Gaming' }));
    expect(add.getByRole('textbox', { name: 'Name' })).toHaveValue('Gaming');
    expect(add.getByRole('textbox', { name: 'Subscription URL (optional)' })).toHaveValue(
      'https://raw.example/games.txt',
    );
    expect(add.getByText(/Region-specific entries/)).toBeInTheDocument();
    expect(add.getByText(/must be a raw domain-list file, not a webpage/)).toBeInTheDocument();
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    await waitFor(() => {
      expect(sent).toEqual([{ name: 'Gaming', subscription_url: 'https://raw.example/games.txt' }]);
    });
    await waitFor(() => {
      expect(add.getByRole('textbox', { name: 'Name' })).toHaveValue('');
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
    const add = card('Add a category');
    await userEvent.type(add.getByRole('textbox', { name: 'Name' }), 'Ads All');
    await userEvent.type(
      add.getByRole('textbox', { name: 'Subscription URL (optional)' }),
      'https://lists.example/ads.txt',
    );
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    const busy = await add.findByRole('button', { name: 'Adding…' });
    expect(busy).toBeDisabled();
    expect(within(busy).getByRole('progressbar')).toBeInTheDocument();
    expect(add.getByRole('status')).toHaveTextContent('a large list can take a minute or two');
    release();
    await waitFor(() => {
      expect(add.getByRole('button', { name: 'Add category' })).toBeEnabled();
    });
    expect(add.queryByRole('status')).not.toBeInTheDocument();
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
    const add = card('Add a category');
    await userEvent.type(add.getByRole('textbox', { name: 'Name' }), 'X');
    await userEvent.type(
      add.getByRole('textbox', { name: 'Subscription URL (optional)' }),
      'http://10.0.0.1/',
    );
    await userEvent.click(add.getByRole('button', { name: 'Add category' }));
    expect(
      await add.findByText(/private\/internal address, which isn't allowed/),
    ).toBeInTheDocument();
  });
});

describe('CategoriesPage — domain lookup', () => {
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
    const lookup = card('Find a domain across categories');
    await userEvent.type(lookup.getByRole('textbox', { name: 'Domain' }), 'm.facebook.com');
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
    expect(within(results).getByText('exempted by override')).toBeInTheDocument();
  });

  it('a bookmarked ?domain= runs on load and says when nothing lists it', async () => {
    const { lookupRequests } = serve();
    render('/categories?domain=nothing.example');
    expect(await screen.findByText(/No category currently lists/)).toHaveTextContent(
      'No category currently lists nothing.example (or any parent domain of it).',
    );
    expect(lookupRequests).toEqual(['nothing.example']);
  });
});
