import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AllowlistOverview } from '@/api/endpoints/allowlist';
import type { DomainRow, DomainsResponse, TargetFilter } from '@/api/endpoints/domains';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { DomainsPage } from './DomainsPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const row = (id: number, display: string, over: Partial<DomainRow> = {}): DomainRow => ({
  id,
  pattern: display.replace(/\./g, '\\.'),
  pattern_display: display,
  is_regex: false,
  mode: 'splice',
  is_global: false,
  note: null,
  ...over,
});

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Alex', username: 'kid1' }],
  groups: [{ id: 2, label: 'TVs', ignored: false }],
  devices: [{ id: 7, label: 'iPad', mac_address: 'aa:bb:cc:dd:ee:01' }],
};

const emptyAllowlist: AllowlistOverview = { groups: [], ungrouped: [], group_names: [] };

function serve({
  items = [row(1, 'a.example'), row(2, 'b.example', { is_global: true, note: 'Shared' })],
  filter = null,
  total = items.length,
  allowlist = emptyAllowlist,
}: {
  items?: DomainRow[];
  filter?: TargetFilter | null;
  total?: number;
  allowlist?: AllowlistOverview;
} = {}) {
  const requests: URLSearchParams[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/domains', ({ request }) => {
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
        any_domains_exist: true,
      };
      return HttpResponse.json(body);
    }),
    http.get('/api/v1/allowlist', () => HttpResponse.json(allowlist)),
  );
  return requests;
}

function render(path = '/domains') {
  return renderWithRouter([{ path: '/domains', element: <DomainsPage /> }], path);
}

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

const alexFilter: TargetFilter = { kind: 'user', id: 5, label: 'Alex', target: 'user:5' };

describe('DomainsPage — filter', () => {
  it('picking a user sets ?target=user:<id>; clear filter removes it', async () => {
    const requests = serve({ filter: alexFilter });
    const { router } = render();
    await screen.findByRole('heading', { name: 'Domains (2)' });
    await userEvent.click(screen.getByRole('combobox', { name: 'Show domains for' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Alex (kid)' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('?target=user%3A5');
    });
    expect(requests.at(-1)?.get('target')).toBe('user:5');
    const hint = await screen.findByText(/Showing domains assigned to/);
    expect(hint).toHaveTextContent(
      "Showing domains assigned to Alex (plus everyone's global domains)",
    );
    // Only for a user filter: the approve-a-page card.
    expect(
      screen.getByRole('heading', { name: 'Approve a specific page for Alex' }),
    ).toBeInTheDocument();
    await userEvent.click(within(hint).getByRole('button', { name: 'clear filter' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('');
    });
  });

  it('a classic ?user_id= link loads the same filtered list', async () => {
    const requests = serve({ filter: alexFilter });
    render('/domains?user_id=5');
    expect(await screen.findByText(/Showing domains assigned to/)).toBeInTheDocument();
    expect(requests[0]?.get('target')).toBe('user:5');
  });

  it('the new domain form preselects the filtered person (D14-1)', async () => {
    serve({ filter: alexFilter });
    render('/domains?target=user:5');
    await screen.findByText(/Showing domains assigned to/);
    const add = card('Add a domain');
    await waitFor(() => {
      expect(add.getByRole('button', { name: 'Alex' })).toBeInTheDocument(); // the tag
    });
  });
});

describe('DomainsPage — list', () => {
  it('rows, access text, legend, and a regex badge', async () => {
    serve({
      items: [
        row(1, '^cdn[0-9]+\\.x$', { is_regex: true, mode: 'bump' }),
        row(2, 'b.example', { is_global: true }),
      ],
    });
    render();
    await screen.findByRole('heading', { name: 'Domains (2)' });
    const regexRow = screen.getByRole('row', { name: /cdn/ });
    expect(within(regexRow).getByText('regex')).toBeInTheDocument();
    expect(regexRow).toHaveTextContent('Per-user/group/device');
    expect(screen.getByRole('row', { name: /b\.example/ })).toHaveTextContent('Everyone');
    expect(screen.getByText('host-only, never decrypted')).toBeInTheDocument();
    // Unfiltered and short: no approve-a-page card, no paging controls.
    expect(
      screen.queryByRole('heading', { name: /Approve a specific page/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /next page/i })).not.toBeInTheDocument();
    expect(
      within(screen.getByRole('row', { name: /b\.example/ })).getByRole('link', { name: 'Manage' }),
    ).toHaveAttribute('href', '/domains/2');
  });

  it('bulk delete and bulk access send ids (+ access); the panel closes when nothing is checked', async () => {
    serve();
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
    await screen.findByRole('heading', { name: 'Domains (2)' });
    const toolbar = screen.getByRole('toolbar');
    expect(within(toolbar).getByRole('button', { name: 'Manage access' })).toBeDisabled();
    await userEvent.click(
      within(screen.getByRole('row', { name: /a\.example/ })).getByRole('checkbox'),
    );
    expect(within(toolbar).getByText('1 domain selected.')).toBeInTheDocument();
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Manage access' }));
    await userEvent.click(await card('Domains (2)').findByRole('checkbox', { name: 'Everyone' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply to checked domains' }));
    await waitFor(() => {
      expect(sent).toEqual([
        [
          'access',
          { ids: [1], access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] } },
        ],
      ]);
    });
    // Applying cleared the selection, so the panel is gone.
    await waitFor(() => {
      expect(
        screen.queryByRole('button', { name: 'Apply to checked domains' }),
      ).not.toBeInTheDocument();
    });

    await userEvent.click(
      within(screen.getByRole('row', { name: /b\.example/ })).getByRole('checkbox'),
    );
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete every checked domain? This cannot be undone.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(sent[1]).toEqual(['delete', { ids: [2] }]);
    });
  });

  it('search sets q and resets the page; the hint names the search', async () => {
    const requests = serve({ total: 60 });
    const { router } = render('/domains?page=2');
    await screen.findByRole('heading', { name: 'Domains (60)' });
    await userEvent.type(
      screen.getByRole('searchbox', { name: 'Search pattern or note…' }),
      'cdn{Enter}',
    );
    await waitFor(() => {
      expect(router.state.location.search).toBe('?q=cdn');
    });
    expect(requests.at(-1)?.get('q')).toBe('cdn');
    expect(await screen.findByText(/showing results for “cdn”/)).toBeInTheDocument();
  });

  it('pagination asks for the next page', async () => {
    const requests = serve({ total: 60 });
    render();
    await screen.findByRole('heading', { name: 'Domains (60)' });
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
    await screen.findByRole('heading', { name: 'Add a domain' });
    const add = card('Add a domain');
    await userEvent.type(add.getByLabelText('Pattern'), 'https://x.example/page');
    await userEvent.click(add.getByRole('button', { name: 'Add domain' }));
    expect(
      await add.findByText(/That looks like a URL, not a domain -- paste just the hostname/),
    ).toBeInTheDocument();
  });

  it('adding sends the form and resets it', async () => {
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
    await screen.findByRole('heading', { name: 'Add a domain' });
    const add = card('Add a domain');
    await userEvent.type(add.getByLabelText('Pattern'), '*.example.com');
    await userEvent.click(add.getByRole('combobox', { name: 'Mode' }));
    await userEvent.click(
      await screen.findByRole('option', { name: 'bump (decrypt, path rules)' }),
    );
    await userEvent.type(add.getByLabelText('Note (optional)'), 'n');
    await userEvent.click(add.getByRole('button', { name: 'Add domain' }));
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
      expect(add.getByLabelText('Pattern')).toHaveValue('');
    });
  });
});

describe('DomainsPage — Global Always Allow', () => {
  const allowlist: AllowlistOverview = {
    groups: [
      {
        id: 3,
        name: 'Messenger Kids',
        scope: { is_global: false, users: ['Alex'], groups: [], devices: [] },
        members: [
          { id: 10, pattern: 'a', pattern_display: 'a.example', is_regex: false, note: null },
          { id: 11, pattern: 'b', pattern_display: 'b.example', is_regex: false, note: 'n' },
        ],
      },
    ],
    ungrouped: [
      {
        id: 12,
        pattern: 'c',
        pattern_display: 'c.example',
        is_regex: false,
        note: null,
        scope: { is_global: false, users: [], groups: [], devices: [] },
      },
    ],
    group_names: ['Messenger Kids'],
  };

  it('groups are collapsed with a summary, remembered when reopened; ungrouped rows show their scope', async () => {
    serve({ allowlist });
    const first = render();
    await screen.findByRole('heading', { name: 'Global Always Allow (3)' });
    const summary = screen.getByRole('button', { name: /Messenger Kids/ });
    expect(summary).toHaveTextContent('2 domains · applies to Alex');
    expect(summary).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByRole('row', { name: /c\.example/ })).toHaveTextContent(
      'Not granted to anyone yet',
    );
    await userEvent.click(summary);
    expect(await screen.findByRole('link', { name: 'Manage group' })).toHaveAttribute(
      'href',
      '/allowlist-groups/3',
    );
    first.unmount();
    render();
    await screen.findByRole('heading', { name: 'Global Always Allow (3)' });
    expect(screen.getByRole('button', { name: /Messenger Kids/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
  });

  it('removing a group confirms with its member count', async () => {
    serve({ allowlist });
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/allowlist-groups/:id', ({ params }) => {
        removed.push(String(params.id));
        return notice('allowlist_groups.delete.done', 'Removed.');
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('button', { name: /Messenger Kids/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Remove group' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(
      'Delete the group “Messenger Kids” and all 2 of its domains? They could get blocked again.',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove group' }));
    await waitFor(() => {
      expect(removed).toEqual(['3']);
    });
  });

  it('the add form offers existing group names and sends the group', async () => {
    serve({ allowlist });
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
    const form = await screen.findByRole('form', { name: 'Add always-allow domain' });
    await userEvent.type(within(form).getByLabelText('Pattern'), 'd.example');
    await userEvent.type(within(form).getByRole('combobox', { name: 'Group (optional)' }), 'Mess');
    await userEvent.click(await screen.findByRole('option', { name: 'Messenger Kids' }));
    await userEvent.click(within(form).getByRole('button', { name: 'Add always-allow domain' }));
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
  });
});
