import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CategoryDetail, CategoryDomainRow } from '@/api/endpoints/categories';
import type { ScheduleRow } from '@/api/endpoints/users';
import type { EntityLookups } from '@/api/endpoints/lookups';
import type { Paginated } from '@/api/types';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { CategoryDetailPage } from './CategoryDetailPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Alex', username: 'kid1' }],
  groups: [],
  devices: [],
};

const domainRow = (
  id: number,
  display: string,
  source: CategoryDomainRow['source'],
): CategoryDomainRow => ({
  id,
  pattern: display.replace(/\./g, '\\.'),
  pattern_display: display,
  is_regex: false,
  source,
});

function detail(over: Partial<CategoryDetail> = {}): CategoryDetail {
  return {
    category: {
      id: 3,
      name: 'Gambling',
      is_global: false,
      subscription_url: null,
      last_synced_at: null,
      service_id: null,
      service_enabled: true,
    },
    service: null,
    domain_count: 2,
    over_threshold: false,
    max_scoped: 5000,
    access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] },
    schedules: [],
    other_schedules: [],
    ...over,
  };
}

function serve(
  body: CategoryDetail = detail(),
  rows: CategoryDomainRow[] = [
    domainRow(10, 'casino.example', 'manual'),
    domainRow(11, 'bets.example', 'subscription'),
  ],
) {
  const domainRequests: URLSearchParams[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/categories/3', () => HttpResponse.json(body)),
    http.get('/api/v1/categories/3/domains', ({ request }) => {
      const params = new URL(request.url).searchParams;
      domainRequests.push(params);
      const shown = params.get('q') ? rows.slice(0, 1) : rows;
      const page: Paginated<CategoryDomainRow> = {
        items: shown,
        page: {
          page: 1,
          per_page: 50,
          total: shown.length,
          total_pages: 1,
          per_page_options: [25, 50],
        },
      };
      return HttpResponse.json(page);
    }),
  );
  return domainRequests;
}

function render(path = '/categories/3') {
  return renderWithRouter(
    [
      { path: '/categories/:categoryId', element: <CategoryDetailPage /> },
      { path: '/rules', element: <p>rules page</p> },
    ],
    path,
  );
}

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

describe('CategoryDetailPage', () => {
  it('a manual-only category opens the add-URL panel and saves the URL', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/categories/3/subscription', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.subscription.set', 'Subscription URL updated.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Gambling' });
    const sub = card('Subscription');
    expect(sub.getByText(/This category follows no list/)).toBeInTheDocument();
    expect(sub.getByRole('button', { name: 'Add subscription URL' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    await userEvent.type(
      sub.getByRole('textbox', { name: 'Subscription URL' }),
      'https://lists.example/g.txt',
    );
    await userEvent.click(sub.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ subscription_url: 'https://lists.example/g.txt' }]);
    });
  });

  it('a subscribed category shows its URL, count and Sync now; the panel starts closed', async () => {
    serve(
      detail({
        category: {
          ...detail().category,
          subscription_url: 'https://lists.example/g.txt',
          last_synced_at: '2026-10-01T12:00:00Z',
        },
        domain_count: 1,
      }),
    );
    const synced: string[] = [];
    server.use(
      http.post('/api/v1/categories/3/sync', () => {
        synced.push('yes');
        return notice('categories.sync.done', 'Synced 1 domains.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Gambling' });
    const sub = card('Subscription');
    expect(sub.getByText('https://lists.example/g.txt')).toBeInTheDocument();
    expect(sub.getByText(/1 domain in all, counting any you added yourself/)).toBeInTheDocument();
    expect(sub.getByRole('button', { name: 'Change subscription URL' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    await userEvent.click(sub.getByRole('button', { name: 'Sync now' }));
    await waitFor(() => {
      expect(synced).toEqual(['yes']);
    });
  });

  it('under the size limit: the full block selector, saved as a whole selection', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/categories/3/access', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.access.done', 'Access updated.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Gambling' });
    const blocked = card('Blocked for');
    await waitFor(() => {
      expect(blocked.getByRole('button', { name: 'Alex' })).toBeInTheDocument();
    });
    await userEvent.click(blocked.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] } },
      ]);
    });
  });

  it('opened again after a change made elsewhere, the forms show what is stored now', async () => {
    serve();
    const { router } = render();
    await screen.findByRole('button', { name: 'Alex' });
    await act(() => router.navigate('/rules'));
    serve(
      detail({
        category: { ...detail().category, subscription_url: 'https://lists.example/new.txt' },
        access: { is_global: true, user_ids: [], group_ids: [], device_ids: [] },
      }),
    );
    await act(() => router.navigate('/categories/3'));
    await waitFor(() => {
      expect(
        card('Blocked for').getByRole('checkbox', { name: 'Block for Everyone' }),
      ).toBeChecked();
    });
    const sub = card('Subscription');
    await userEvent.click(sub.getByRole('button', { name: 'Change subscription URL' }));
    expect(sub.getByRole('textbox', { name: 'Subscription URL' })).toHaveValue(
      'https://lists.example/new.txt',
    );
  });

  it('over the size limit: the same block selector, with the filter-list hint', async () => {
    serve(detail({ over_threshold: true, domain_count: 9000 }));
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/categories/3/access', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.access.done', 'Access updated.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Gambling' });
    const blocked = card('Blocked for');
    expect(blocked.getByText(/works like a filter list/)).toBeInTheDocument();
    await waitFor(() => {
      expect(blocked.getByRole('button', { name: 'Alex' })).toBeInTheDocument();
    });
    await userEvent.click(blocked.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { access: { is_global: false, user_ids: [5], group_ids: [], device_ids: [] } },
      ]);
    });
  });

  it('domains: source chips, Remove only for manual rows, and search writes ?q', async () => {
    const requests = serve();
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/category-domains/:id', ({ params }) => {
        removed.push(String(params.id));
        return notice('categories.domains.delete.done', 'Domain removed.');
      }),
    );
    const { router } = render();
    await screen.findByRole('heading', { name: 'Domains (2)' });
    const manual = screen.getByRole('row', { name: /casino\.example/ });
    const synced = screen.getByRole('row', { name: /bets\.example/ });
    expect(manual).toHaveTextContent('manual');
    expect(synced).toHaveTextContent('subscription');
    expect(within(synced).queryByRole('button', { name: 'Remove' })).toBeNull();
    // Two rows fit the smallest page size: no paging controls (classic behavior).
    expect(screen.queryByRole('button', { name: /next page/i })).toBeNull();
    await userEvent.click(within(manual).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(removed).toEqual(['10']);
    });
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search domains…' }), 'casino');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('?q=casino');
    });
    expect(await screen.findByRole('heading', { name: 'Domains (1 of 2)' })).toBeInTheDocument();
    expect(requests.at(-1)?.get('q')).toBe('casino');
  });

  it('adding one domain sends the pattern and regex flag; the paste box sends the raw text', async () => {
    serve();
    const sent: [string, unknown][] = [];
    server.use(
      http.post('/api/v1/categories/3/domains', async ({ request }) => {
        sent.push(['one', await request.json()]);
        return notice('categories.domains.add.done', 'Domain added.');
      }),
      http.post('/api/v1/categories/3/domains/bulk', async ({ request }) => {
        sent.push(['bulk', await request.json()]);
        return notice('categories.domains.bulk_add.done', 'Added 2 domains.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Domains (2)' });
    const one = screen.getByRole('form', { name: 'Add domain' });
    await userEvent.type(within(one).getByRole('textbox', { name: 'Pattern' }), '*.poker.example');
    await userEvent.click(within(one).getByRole('button', { name: 'Add domain' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add many domains at once' }));
    const bulk = screen.getByRole('form', { name: 'Add many domains at once' });
    await userEvent.type(
      within(bulk).getByRole('textbox', { name: 'Domains, one per line' }),
      'www.a.example{enter}https://b.example/x',
    );
    await userEvent.click(within(bulk).getByRole('button', { name: 'Add pasted domains' }));
    await waitFor(() => {
      expect(sent).toEqual([
        ['one', { pattern: '*.poker.example', is_regex: false }],
        ['bulk', { patterns: 'www.a.example\nhttps://b.example/x' }],
      ]);
    });
  });

  it('a blocked service shows its service, its unused rules and no way to edit its domains', async () => {
    serve(
      detail({
        category: {
          id: 3,
          name: 'Chat',
          is_global: true,
          subscription_url: null,
          last_synced_at: '2026-11-21T12:00:00Z',
          service_id: 'chat',
          service_enabled: true,
        },
        service: {
          id: 'chat',
          name: 'Chat',
          group: 'messenger',
          listed: true,
          entry_count: 2,
          skipped: [{ rule: '@@||ok.chat.example^', reason: 'exception' }],
          also_blocked_by: [{ id: 4, name: 'Social', count: 1 }],
        },
      }),
      [
        domainRow(11, 'chat.example', 'subscription'),
        domainRow(12, 'talk.example', 'subscription'),
      ],
    );
    render();
    await screen.findByRole('heading', { name: 'Chat' });
    const service = card('Blocked service');
    expect(service.getByText(/Messengers/)).toBeInTheDocument();
    expect(service.getByText(/On: it blocks whoever is set below/)).toBeInTheDocument();
    expect(service.getByRole('link', { name: 'Social' })).toHaveAttribute('href', '/categories/4');
    expect(service.getByText(/Turning this service off leaves/)).toBeInTheDocument();
    await userEvent.click(service.getByRole('button', { name: '1 rule not used' }));
    expect(service.getByRole('row', { name: /@@\|\|ok\.chat\.example\^/ })).toHaveTextContent(
      'An exception (@@)',
    );
    expect(screen.queryByRole('heading', { name: 'Subscription' })).toBeNull();
    await screen.findByText('talk.example');
    expect(screen.queryByRole('form', { name: 'Add domain' })).toBeNull();
    expect(screen.queryByRole('form', { name: 'Add many domains at once' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();
  });

  it('a deleted category says so with a link back to the list', async () => {
    server.use(
      http.get('/api/v1/categories/3', () =>
        HttpResponse.json(
          {
            error: {
              code: 'categories.not_found',
              text: 'That category no longer exists.',
              params: {},
            },
          },
          { status: 404 },
        ),
      ),
    );
    render();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('That category no longer exists.');
    expect(within(alert).getByRole('link', { name: 'All categories' })).toHaveAttribute(
      'href',
      '/rules?tab=categories',
    );
  });
});

const scheduleRow = (over: Partial<ScheduleRow> = {}): ScheduleRow => ({
  id: 7,
  name: 'Bedtime',
  time_zone: 'America/New_York',
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 1,
  windows: [{ days: ['mon', 'tue', 'wed', 'thu', 'fri'], start_time: '21:00', end_time: '06:00' }],
  targets: {
    everyone: false,
    users: [{ id: 5, name: 'Alex' }],
    groups: [{ id: 2, name: 'TVs' }],
    devices: [],
  },
  on_now: true,
  until: '2026-10-13T10:00:00Z',
  on_devices: [],
  shifted: false,
  category_ids: [3],
  ...over,
});

describe('CategoryDetailPage: Schedules card (internal #256)', () => {
  it('lists each schedule with its windows, who it is for and Active now; Remove takes one out', async () => {
    serve(
      detail({
        schedules: [
          scheduleRow(),
          scheduleRow({
            id: 8,
            name: 'House',
            is_global: true,
            is_fallback: true,
            targets: { everyone: true, users: [], groups: [], devices: [] },
            on_now: false,
            until: null,
          }),
        ],
      }),
    );
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/categories/3/schedules/:sid', ({ params }) => {
        removed.push(String(params.sid));
        return notice('categories.schedules.removed', 'Gambling is no longer blocked by Bedtime.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Schedules (2)' });
    const schedules = card('Schedules (2)');
    expect(schedules.getByText(/separate from "Blocked for" above/)).toBeInTheDocument();
    const bedtime = schedules.getByRole('row', { name: /Bedtime/ });
    expect(within(bedtime).getByRole('link', { name: 'Bedtime' })).toHaveAttribute(
      'href',
      '/schedules/7?from=category:3',
    );
    expect(bedtime).toHaveTextContent('Mon–Fri 9:00 PM–6:00 AM');
    expect(bedtime).toHaveTextContent('America/New_York');
    expect(within(bedtime).getByRole('link', { name: 'Alex' })).toHaveAttribute('href', '/users/5');
    expect(within(bedtime).getByRole('link', { name: 'TVs (group)' })).toHaveAttribute(
      'href',
      '/groups/2',
    );
    expect(within(bedtime).getByText('Active now')).toBeInTheDocument();
    expect(bedtime).toHaveTextContent(/until /);
    const house = schedules.getByRole('row', { name: /House/ });
    expect(within(house).getByText('Everyone')).toBeInTheDocument();
    expect(within(house).getByText('fallback')).toBeInTheDocument();
    expect(within(house).queryByText('Active now')).toBeNull();
    await userEvent.click(within(bedtime).getByRole('button', { name: 'Remove from Bedtime' }));
    await waitFor(() => {
      expect(removed).toEqual(['7']);
    });
  });

  it('adds it to another schedule from the picker, flagging a full lockout', async () => {
    serve(
      detail({
        other_schedules: [
          { id: 9, name: 'Lockdown', lockout_all: true, is_fallback: false, is_global: false },
          { id: 10, name: 'School', lockout_all: false, is_fallback: false, is_global: true },
        ],
      }),
    );
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/categories/3/schedules', async ({ request }) => {
        sent.push(await request.json());
        return notice('categories.schedules.added', 'Gambling is now blocked while School is on.');
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Schedules (0)' });
    const schedules = card('Schedules (0)');
    expect(schedules.getByText("Gambling isn't in any schedule yet.")).toBeInTheDocument();
    const add = schedules.getByRole('button', { name: 'Add to schedule' });
    expect(add).toBeDisabled();
    await userEvent.click(schedules.getByRole('combobox', { name: 'Add to a schedule' }));
    expect(screen.getByRole('option', { name: 'Lockdown (full lockout)' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('option', { name: 'Lockdown (full lockout)' }));
    expect(schedules.getByText(/would have no effect in it/)).toBeInTheDocument();
    await userEvent.click(schedules.getByRole('combobox', { name: 'Add to a schedule' }));
    await userEvent.click(screen.getByRole('option', { name: 'School (Everyone)' }));
    await userEvent.click(add);
    await waitFor(() => {
      expect(sent).toEqual([{ schedule_id: 10 }]);
    });
  });

  it('over the size limit: any schedule can be picked, and none is flagged', async () => {
    serve(
      detail({
        over_threshold: true,
        domain_count: 9000,
        schedules: [scheduleRow()],
        other_schedules: [
          { id: 9, name: 'Mine', lockout_all: false, is_fallback: false, is_global: false },
          { id: 10, name: 'House', lockout_all: false, is_fallback: false, is_global: true },
        ],
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Schedules (1)' });
    const schedules = card('Schedules (1)');
    expect(schedules.queryByText('not enforced')).toBeNull();
    await userEvent.click(schedules.getByRole('combobox', { name: 'Add to a schedule' }));
    expect(screen.getByRole('option', { name: 'Mine' })).not.toHaveAttribute('aria-disabled');
    expect(screen.getByRole('option', { name: 'House (Everyone)' })).not.toHaveAttribute(
      'aria-disabled',
    );
  });

  it('with no schedules at all, it says so and links to the Schedules tab', async () => {
    serve();
    render();
    await screen.findByRole('heading', { name: 'Schedules (0)' });
    const schedules = card('Schedules (0)');
    expect(
      schedules.getByRole('link', { name: 'Create one in Rules > Schedules' }),
    ).toHaveAttribute('href', '/rules?tab=schedules');
    expect(schedules.queryByRole('combobox')).toBeNull();
  });

  it('in every schedule already: no picker, a note instead', async () => {
    serve(detail({ schedules: [scheduleRow({ lockout_all: true })] }));
    render();
    await screen.findByRole('heading', { name: 'Schedules (1)' });
    const schedules = card('Schedules (1)');
    expect(schedules.getByText('It is in every schedule.')).toBeInTheDocument();
    expect(schedules.getByText(/a category in it has no effect there/)).toBeInTheDocument();
    expect(schedules.queryByRole('combobox')).toBeNull();
  });
});
