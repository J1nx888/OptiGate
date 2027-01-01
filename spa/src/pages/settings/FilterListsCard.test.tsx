import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type { FilterList } from '@/api/endpoints/filterLists';
import { unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { FilterListsCard } from './FilterListsCard';

const list = (over: Partial<FilterList> = {}): FilterList => ({
  id: 1,
  name: 'AdGuard DNS filter',
  url: 'https://adguardteam.github.io/HostlistsRegistry/assets/filter_1.txt',
  local: false,
  enabled: true,
  allowlist: false,
  builtin: true,
  rule_count: 120000,
  skipped_count: 42,
  skipped_by: { cosmetic: 40, url_path: 2 },
  excluded_count: 0,
  last_synced_at: '2026-10-07T12:00:00Z',
  last_error: null,
  ...over,
});

const LISTS = [
  list(),
  list({
    id: 7,
    name: 'Extra ads',
    url: 'https://lists.example/ads.txt',
    builtin: false,
    rule_count: 10,
    skipped_count: 0,
    skipped_by: {},
    last_error: 'HTTP 503 fetching https://lists.example/ads.txt',
  }),
];

/** Serves the lists; records every write as [method path, body]. */
function serve(items: FilterList[] = LISTS, scope: 'own' | 'all' = 'own') {
  const writes: [string, unknown][] = [];
  server.use(
    http.get('/api/v1/filter-lists', () =>
      HttpResponse.json({ items, update_requested_at: null, rewrite_scope: scope }),
    ),
    http.all('/api/v1/filter-lists*', async ({ request }) => {
      const path = new URL(request.url).pathname.replace('/api/v1', '');
      writes.push([
        `${request.method} ${path}`,
        request.method === 'DELETE' ? null : await request.json(),
      ]);
      return HttpResponse.json({
        notice: {
          code: 'filter_lists.update.requested',
          text: 'Done.',
          params: {},
          level: 'success',
        },
      });
    }),
  );
  return writes;
}

beforeEach(unfoldAll);

describe('FilterListsCard', () => {
  it('lists every list with its counts and error, and only an added list can be removed', async () => {
    serve();
    renderPage(<FilterListsCard />);
    const table = within(await screen.findByRole('table', { name: 'Filter lists' }));
    const builtin = within(table.getByText('AdGuard DNS filter').closest('tr') as HTMLElement);
    const added = within(table.getByText('Extra ads').closest('tr') as HTMLElement);

    expect(builtin.getByText('Built-in')).toBeInTheDocument();
    expect(builtin.getByText('42')).toBeInTheDocument();
    expect(builtin.queryByRole('button', { name: 'Remove' })).not.toBeInTheDocument();
    expect(added.getByText('HTTP 503 fetching https://lists.example/ads.txt')).toBeInTheDocument();
    expect(added.getByRole('button', { name: 'Remove' })).toBeInTheDocument();
  });

  const OLDER = '2026-10-01T12:00:00Z';
  const NEWER = '2026-10-07T12:00:00Z';
  const FAILED = 'HTTP 503 fetching https://lists.example/ads.txt';

  it.each([
    [
      'one failing',
      [{ last_synced_at: NEWER }, { last_synced_at: OLDER, last_error: FAILED }, {}],
      '3 lists on, 1 has a problem',
    ],
    [
      'two failing, one of them never downloaded',
      [{ last_error: FAILED }, { last_synced_at: null, last_error: FAILED }, {}],
      '3 lists on, 2 have a problem',
    ],
    [
      'one waiting for its first download',
      [{}, { last_synced_at: null }],
      '2 lists on, 1 not downloaded yet',
    ],
    [
      'all fine: the one updated longest ago',
      [{ last_synced_at: NEWER }, { last_synced_at: OLDER }],
      '2 lists, updated 10/01/2026',
    ],
    [
      'the failing one turned off',
      [{ last_synced_at: NEWER }, { enabled: false, last_synced_at: OLDER, last_error: FAILED }],
      '1 list, updated 10/07/2026',
    ],
  ])('folded, with %s', async (_case, lists, words) => {
    serve(lists.map((over, index) => list({ id: index + 1, name: `List ${index}`, ...over })));
    renderPage(<FilterListsCard />);
    const header = await screen.findByRole('button', { name: /^Ads and trackers/ });
    await waitFor(() => {
      expect(header).toHaveTextContent(words);
    });
  });

  it('turning a list off sends enabled false', async () => {
    const writes = serve();
    renderPage(<FilterListsCard />);
    await userEvent.click(await screen.findByLabelText('Use AdGuard DNS filter'));
    await waitFor(() => {
      expect(writes).toEqual([['PATCH /filter-lists/1', { enabled: false }]]);
    });
  });

  it('removing an added list asks first, then deletes it', async () => {
    const writes = serve();
    renderPage(<FilterListsCard />);
    const row = within((await screen.findByText('Extra ads')).closest('tr') as HTMLElement);
    await userEvent.click(row.getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(writes).toEqual([['DELETE /filter-lists/7', null]]);
    });
  });

  it('adding a list posts its name, address and exception flag; a refused address shows under it', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<FilterListsCard />);
    const form = within(await screen.findByRole('form', { name: 'Add a filter list' }));
    await user.type(form.getByRole('textbox', { name: 'Name' }), 'Unbreak extra');
    await user.type(
      form.getByRole('textbox', { name: 'List address' }),
      'https://lists.example/unbreak.txt',
    );
    await user.click(form.getByRole('checkbox', { name: 'Exception list' }));
    await user.click(form.getByRole('button', { name: 'Add' }));
    await waitFor(() => {
      expect(writes).toEqual([
        [
          'POST /filter-lists',
          { name: 'Unbreak extra', url: 'https://lists.example/unbreak.txt', allowlist: true },
        ],
      ]);
    });

    server.use(
      http.post('/api/v1/filter-lists', () =>
        HttpResponse.json(
          {
            error: {
              code: 'categories.url.private',
              text: 'That address points inside a private network.',
              params: {},
              field: 'url',
            },
          },
          { status: 400 },
        ),
      ),
    );
    await user.type(form.getByRole('textbox', { name: 'Name' }), 'Router');
    await user.type(form.getByRole('textbox', { name: 'List address' }), 'http://192.168.1.1/x');
    await user.click(form.getByRole('button', { name: 'Add' }));
    expect(await form.findByText(/points inside a private network/)).toBeInTheDocument();
    expect(form.getByRole('textbox', { name: 'List address' })).toHaveAttribute(
      'aria-invalid',
      'true',
    );
  });

  it('update now asks the server to update every list', async () => {
    const writes = serve();
    renderPage(<FilterListsCard />);
    await userEvent.click(await screen.findByRole('button', { name: 'Update now' }));
    await waitFor(() => {
      expect(writes).toEqual([['POST /filter-lists/update', {}]]);
    });
  });

  it('a skipped count opens the skips of that list by reason and its lines left out by conditions', async () => {
    serve([
      list({
        id: 3,
        name: 'uBO - Badware',
        skipped_count: 42,
        skipped_by: { url_path: 30, cosmetic: 10, unknown_client: 2 },
        excluded_count: 5,
      }),
    ]);
    renderPage(<FilterListsCard />);
    const count = await screen.findByRole('button', {
      name: 'uBO - Badware: 42 skipped. Show why',
    });
    expect(count).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(count);

    const details = await screen.findByRole('table', { name: 'Skipped in uBO - Badware' });
    expect(
      within(details)
        .getAllByRole('row')
        .map((row) =>
          within(row)
            .getAllByRole('cell')
            .map((cell) => cell.textContent),
        ),
    ).toEqual([
      ['Page styling and scripts (##, +js, $generichide): a DNS server sees no pages', '10'],
      [
        'Parts of web addresses (paths, prefixes, URL patterns): a DNS server sees only names',
        '30',
      ],
      ["Rules for a device, person or group OptiGate doesn't have ($client)", '2'],
      [
        'Lines left out by !#if conditions (written for other browsers or phones), not counted as skipped',
        '5',
      ],
    ]);
    expect(count).toHaveAttribute('aria-expanded', 'true');
  });

  it('custom answers come from your own lists until every list is chosen', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<FilterListsCard />);
    const choice = await screen.findByRole('group', { name: 'Custom answers from' });
    const own = within(choice).getByRole('button', { name: 'Your own lists' });
    const all = within(choice).getByRole('button', { name: 'Every list' });
    expect(own).toHaveAttribute('aria-pressed', 'true');
    expect(all).toHaveAttribute('aria-pressed', 'false');

    await user.click(own);
    expect(writes).toEqual([]);
    await user.click(all);

    await waitFor(() => {
      expect(writes).toEqual([['PUT /filter-lists/rewrite-scope', { scope: 'all' }]]);
    });
  });
});
