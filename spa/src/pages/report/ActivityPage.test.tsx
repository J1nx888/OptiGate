import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { deviceKeys } from '@/api/endpoints/devices';
import type { DnsExplanation } from '@/api/endpoints/dnsExplain';
import type { EntityLookups } from '@/api/endpoints/lookups';
import type {
  ActivityRow,
  ApproveInput,
  DnsHousehold,
  ReportDnsActivity,
  ReportResponse,
  TopSite,
  ReportTraffic,
} from '@/api/endpoints/report';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import type { TimePeriod } from '@/api/types';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { ActivityPage } from './ActivityPage';

// 10:05 AM in New York.
const TS = '2026-10-01T14:05:09Z';

const row = (id: number, over: Partial<ActivityRow> = {}): ActivityRow => ({
  id,
  ts: TS,
  approval_requested_at: null,
  username: 'ava',
  user_id: 5,
  person: 'Ava',
  device_id: null,
  device_label: null,
  device_mac: null,
  ip_address: null,
  domain: 'blocked.example',
  path: null,
  series_id: null,
  series_name: null,
  item: null,
  allowed: false,
  reason: 'domain_not_assigned',
  blocked_by: null,
  approvable: true,
  asked_from_kids: false,
  key: String(id),
  times: 1,
  devices: 1,
  ...over,
});

const site = (domain: string, over: Partial<TopSite> = {}): TopSite => ({
  domain,
  times: 3,
  blocked: 0,
  may_open: false,
  who: ['Ava'],
  allow: null,
  ...over,
});

const period = (over: Partial<TimePeriod> = {}): TimePeriod => ({
  range: 'today',
  start: '2026-10-01T04:00:00Z',
  end: '2026-10-01T14:05:00Z',
  from: '2026-10-01T00:00',
  to: '2026-10-01T10:05',
  unit: 'hour',
  error: null,
  presets: ['today', '1h', '24h', '3d', '7d', '14d', '30d'],
  default: 'today',
  max_custom_days: 90,
  ...over,
});

const traffic = (over: Partial<ReportTraffic> = {}): ReportTraffic => ({
  counted_from: '2026-09-20T14:00:00Z',
  from: '2026-09-24T14:00:00Z',
  unit: 'day',
  unwanted: { count: 1240, regular: 11300, pct: 11 },
  own_rules: { count: 342 },
  lookups: { count: 12000, allowed: 9658, unwanted: 1240, own_rules: 302, system: 800 },
  devices: [
    { device_id: 7, name: 'Phone', lookups: 9000, blocked: 1800 },
    { device_id: null, name: null, lookups: 3000, blocked: 542 },
  ],
  bars: [
    {
      start: '2026-09-30T04:00:00Z',
      end: '2026-10-01T04:00:00Z',
      partial: false,
      unwanted: 600,
      regular: 5300,
      own_rules: 142,
      lookups: 5800,
      blocked: 1100,
    },
    {
      start: '2026-10-01T04:00:00Z',
      end: '2026-10-01T14:05:00Z',
      partial: true,
      unwanted: 640,
      regular: 6000,
      own_rules: 200,
      lookups: 6200,
      blocked: 1242,
    },
  ],
  by_rule: [
    { rule: 'category', name: 'Games', count: 300 },
    { rule: 'crunchyroll', name: null, count: 42 },
  ],
  top_unwanted: [{ domain: 'ads.example', count: 12 }],
  hours: Array.from({ length: 24 }, (_, hour) => ({ hour, allowed: hour, blocked: 1 })),
  ...over,
});

const view = (over: Partial<ReportResponse> = {}): ReportResponse => ({
  filters: {
    target: null,
    status: '',
    period: period(),
    show_routine: false,
    show_native_blocks: false,
    is_default: true,
  },
  resolver_error: null,
  totals: { total: 4, allowed: 1, blocked: 3, blocked_pct: 75 },
  hidden: { routine: 0, native_blocks: 0 },
  retention: null,
  bars: [
    {
      start: '2026-09-30T04:00:00Z',
      end: '2026-10-01T04:00:00Z',
      partial: false,
      allowed: 0,
      blocked: 1,
    },
    {
      start: '2026-10-01T04:00:00Z',
      end: '2026-10-01T14:05:00Z',
      partial: true,
      allowed: 1,
      blocked: 2,
    },
  ],
  top_sites: [site('blocked.example')],
  rows: [row(1)],
  row_total: 1,
  ...over,
});

const household = (
  over: Partial<Extract<DnsHousehold, { available: true }>> = {},
): DnsHousehold => ({
  available: true,
  from: '2026-09-24T14:05:00Z',
  partial: false,
  days: 30,
  top_domains: [{ name: 'www.example.org', count: 120 }],
  top_blocked: [{ name: 'ads.example.com', count: 50 }],
  cached_entries: 4321,
  ...over,
});

const activity = (over: Partial<ReportDnsActivity> = {}): ReportDnsActivity => ({
  traffic: traffic(),
  household: household(),
  ...over,
});

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Ava', username: 'ava' }],
  groups: [{ id: 2, label: 'TVs', ignored: false }],
  devices: [{ id: 7, label: 'Phone', mac_address: 'aa:bb:cc:dd:ee:07' }],
};

/** Serves the page's two answers; returns the query strings it was asked with. */
function serveReport(
  body: ReportResponse | ((params: URLSearchParams) => ReportResponse),
  dnsActivity: ReportDnsActivity = activity(),
) {
  const seen: string[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/report/dns-activity', () => HttpResponse.json(dnsActivity)),
    http.get('/api/v1/report', ({ request }) => {
      const params = new URL(request.url).searchParams;
      seen.push(params.toString());
      return HttpResponse.json(typeof body === 'function' ? body(params) : body);
    }),
  );
  return seen;
}

function serveApprove(...answers: unknown[]) {
  const bodies: ApproveInput[] = [];
  server.use(
    http.post('/api/v1/report/approve', async ({ request }) => {
      bodies.push((await request.json()) as ApproveInput);
      const answer = answers[Math.min(bodies.length - 1, answers.length - 1)];
      return answer instanceof Response
        ? answer
        : HttpResponse.json(answer as Record<string, unknown>);
    }),
  );
  return bodies;
}

const renderReport = (path = '/report') =>
  renderWithRouter(
    [
      { path: '/report', element: <ActivityPage /> },
      { path: '/domains/:domainId', element: <p>domain page</p> },
      { path: '/allowlist-groups/:groupId', element: <p>allowlist group page</p> },
      { path: '/devices', element: <p>devices page</p> },
      { path: '/devices/:deviceId', element: <p>device page</p> },
    ],
    path,
  );

/** The row of a list that says `text`. */
function item(text: RegExp | string) {
  const root = screen.getByText(text).closest('li');
  if (!root) throw new Error('no row');
  return within(root);
}

const openMore = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: 'More filters' }));

async function choose(user: ReturnType<typeof userEvent.setup>, box: string, option: string) {
  await user.click(screen.getByRole('combobox', { name: box }));
  await user.click(await screen.findByRole('option', { name: option }));
}

const APPROVED = {
  outcome: 'approved',
  notice: {
    code: 'report.approve.domain_done',
    text: 'Approved blocked.example for ava.',
    params: { domain: 'blocked.example', who: 'ava' },
    level: 'success',
  },
};

describe('ActivityPage', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date('2026-10-01T18:00:00Z') });
  });
  afterEach(() => {
    vi.useRealTimers();
  });
  const setup = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime.bind(vi) });

  it('says in one sentence what was recorded, and what is left out of it', async () => {
    serveReport(view({ hidden: { routine: 1412, native_blocks: 1 } }));
    renderReport();

    expect(
      await screen.findByText('Today: 4 things recorded, 3 blocked (75%).'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'The same site counts once in 5 minutes. Not counted: 1,412 ordinary allowed lookups and 1 block from filter lists (under More filters).',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('figure', { name: 'Allowed and blocked over the time chosen' }),
    ).toHaveTextContent('One bar per hour. The ones at the ends can cover less.');
    expect(screen.queryByRole('button', { name: 'Clear filters' })).not.toBeInTheDocument();
  });

  it.each([
    [
      'blocked',
      { total: 3, allowed: 0, blocked: 3, blocked_pct: 100 },
      'Today: 3 things blocked for Ava.',
    ],
    [
      'allowed',
      { total: 1, allowed: 1, blocked: 0, blocked_pct: 0 },
      'Today: 1 thing allowed for Ava.',
    ],
    ['', { total: 0, allowed: 0, blocked: 0, blocked_pct: 0 }, 'Today: nothing recorded for Ava.'],
  ] as const)('words the sentence for %o', async (status, totals, sentence) => {
    const target = { kind: 'user', id: 5, label: 'Ava', target: 'user:5' } as const;
    serveReport(view({ totals, filters: { ...view().filters, status, target } }));
    renderReport();

    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });

  it('shows no chart and no rows when nothing happened', async () => {
    serveReport(
      view({
        totals: { total: 0, allowed: 0, blocked: 0, blocked_pct: 0 },
        top_sites: [],
        rows: [],
        row_total: 0,
      }),
    );
    const user = setup();
    renderReport();

    expect(await screen.findByText('Nothing like that in this time.')).toBeInTheDocument();
    expect(screen.queryByRole('figure')).not.toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Most visited' }));
    expect(
      within(screen.getByRole('tabpanel', { name: 'Most visited' })).getByText(
        'Nothing like that in this time.',
      ),
    ).toBeVisible();
  });

  it('shows the resolver banner', async () => {
    serveReport(view({ resolver_error: 'HTTP 401' }));
    renderReport();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "OptiGate can't look up Crunchyroll shows right now (HTTP 401).",
    );
  });

  describe('the filters', () => {
    const answering = (params: URLSearchParams) =>
      view({
        filters: {
          ...view().filters,
          target: params.get('target')
            ? { kind: 'user', id: 5, label: 'Ava', target: 'user:5' }
            : null,
          status: (params.get('status') ?? '') as '' | 'blocked',
          period: period({ range: params.get('range') ?? 'today' }),
          show_routine: params.get('show_routine') === '1',
          is_default: params.toString() === '',
        },
      });

    it('counts each choice at once, in the address, and keeps the open tab', async () => {
      const seen = serveReport(answering);
      const user = setup();
      const { router } = renderReport('/report?tab=visited&user=ava');
      await screen.findByRole('heading', { name: 'Most visited' });
      expect(seen[0]).toBe('user=ava');

      await choose(user, 'Who', 'Ava (kid)');
      await waitFor(() => {
        expect(seen.at(-1)).toBe('target=user%3A5');
      });
      await choose(user, 'Show', 'Blocked only');
      await choose(user, 'When', 'Last 30 days');
      await openMore(user);
      await user.click(screen.getByRole('checkbox', { name: 'Show ordinary allowed lookups' }));

      await waitFor(() => {
        expect(seen.at(-1)).toBe('target=user%3A5&status=blocked&range=30d&show_routine=1');
      });
      expect(router.state.location.search).toBe(
        '?tab=visited&target=user%3A5&status=blocked&range=30d&show_routine=1',
      );
      expect(screen.getByRole('heading', { name: 'Most visited' })).toBeInTheDocument();

      await user.click(await screen.findByRole('button', { name: 'Clear filters' }));
      expect(router.state.location.search).toBe('?tab=visited');
    });

    it('keeps the part a #hash opened', async () => {
      Element.prototype.scrollIntoView = vi.fn();
      serveReport(answering);
      const user = setup();
      renderReport('/report#dns-activity');
      await screen.findByRole('heading', { name: 'Every name looked up' });

      await choose(user, 'Show', 'Blocked only');

      expect(await screen.findByText(/things blocked/)).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Every name looked up' })).toBeInTheDocument();
    });

    it('opens More filters when one of them is on', async () => {
      serveReport(answering);
      renderReport('/report?show_routine=1');
      expect(
        await screen.findByRole('checkbox', { name: 'Show ordinary allowed lookups' }),
      ).toBeChecked();
      expect(screen.getByRole('button', { name: 'More filters' })).toHaveAttribute(
        'aria-expanded',
        'true',
      );
    });

    it('a refresh keeps the dates being typed and the rows opened (internal #463)', async () => {
      let polls = 0;
      const seen = serveReport(() => {
        polls++;
        // Today's end moves with the clock, and the newest of a row's times with it.
        return view({
          filters: { ...view().filters, period: period({ end: `2026-10-01T1${polls}:00:00Z` }) },
          rows: [row(polls, { key: 'blocked', times: polls + 1 })],
        });
      });
      const user = setup();
      renderReport();
      await screen.findByText('blocked.example');
      await user.click(screen.getByRole('button', { name: 'Each time: blocked.example' }));
      await choose(user, 'When', 'Choose dates');
      fireEvent.change(screen.getByLabelText(/^From \(/), {
        target: { value: '2026-09-30T09:00' },
      });

      await act(async () => {
        await vi.advanceTimersByTimeAsync(31_000);
      });
      await waitFor(() => {
        expect(seen.length).toBeGreaterThan(1);
      });

      expect(screen.getByLabelText(/^From \(/)).toHaveValue('2026-09-30T09:00');
      expect(screen.getByRole('button', { name: 'Each time: blocked.example' })).toHaveAttribute(
        'aria-expanded',
        'true',
      );
    });

    it('never asks again while the last answer is still on its way', async () => {
      const seen: string[] = [];
      serveReport(view());
      server.use(
        http.get('/api/v1/report', async ({ request }) => {
          seen.push(request.url);
          await delay('infinite');
        }),
      );
      renderReport();
      await waitFor(() => {
        expect(seen).toHaveLength(1);
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(100_000);
      });
      expect(seen).toHaveLength(1);
    });
  });

  describe('the period (internal #254)', () => {
    it("offers today, every other period and dates of one's own", async () => {
      const seen = serveReport(view());
      const user = setup();
      const { router } = renderReport();
      await user.click(await screen.findByRole('combobox', { name: 'When' }));
      expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual([
        'Today',
        'Last hour',
        'Last 24 hours',
        'Last 3 days',
        'Last 7 days',
        'Last 14 days',
        'Last 30 days',
        'Choose dates',
      ]);
      await user.click(screen.getByRole('option', { name: 'Choose dates' }));
      // They start at the period shown, in the household's zone.
      const from = screen.getByLabelText(/^From \(/);
      expect(from).toHaveValue('2026-10-01T00:00');
      expect(from).toHaveAttribute('max', '2026-10-01T14:00');
      expect(screen.getByLabelText(/^To \(/)).not.toHaveAttribute('max');
      expect(seen).toHaveLength(1);

      fireEvent.change(from, { target: { value: '2026-09-30T09:00' } });
      fireEvent.change(screen.getByLabelText(/^To \(/), { target: { value: '2026-09-30T15:00' } });
      await user.click(screen.getByRole('button', { name: 'Show these dates' }));

      const asked = 'range=custom&from=2026-09-30T09%3A00&to=2026-09-30T15%3A00';
      expect(router.state.location.search).toBe(`?${asked}`);
      await waitFor(() => {
        expect(seen.at(-1)).toBe(asked);
      });
    });

    it('says what is wrong with the dates and does not use them', async () => {
      serveReport(view());
      const user = setup();
      const { router } = renderReport('/report?status=blocked');
      await screen.findByText('blocked.example');
      await choose(user, 'When', 'Choose dates');
      fireEvent.change(screen.getByLabelText(/^From \(/), {
        target: { value: '2026-09-30T15:00' },
      });
      fireEvent.change(screen.getByLabelText(/^To \(/), { target: { value: '2026-09-30T09:00' } });

      expect(screen.getByText('The start has to be before the end.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Show these dates' })).toBeDisabled();
      expect(router.state.location.search).toBe('?status=blocked');
    });

    it('passes an old days link on as it is', async () => {
      const seen = serveReport(
        view({ filters: { ...view().filters, period: period({ range: '30d', unit: 'day' }) } }),
      );
      renderReport('/report?days=30');
      expect(await screen.findByText(/^Last 30 days: 4 things recorded/)).toBeVisible();
      expect(seen[0]).toBe('days=30');
    });

    it('names chosen dates by their own start and end, and keeps them chosen', async () => {
      serveReport(
        view({
          filters: {
            ...view().filters,
            is_default: false,
            period: period({
              range: 'custom',
              start: '2026-09-30T13:00:00Z',
              end: '2026-09-30T19:00:00Z',
              from: '2026-09-30T09:00',
              to: '2026-09-30T15:00',
            }),
          },
        }),
      );
      renderReport('/report?range=custom&from=2026-09-30T09:00&to=2026-09-30T15:00');

      expect(
        await screen.findByText(/^09\/30\/2026, 9:00 AM – 3:00 PM EDT: 4 things recorded/),
      ).toBeVisible();
      expect(screen.getByLabelText(/^From \(/)).toHaveValue('2026-09-30T09:00');
      expect(screen.queryByRole('button', { name: 'Show these dates' })).not.toBeInTheDocument();
    });

    it('an end still to come stays the end, however often the page refreshes', async () => {
      const asked = 'range=custom&from=2026-09-30T09%3A00&to=2026-10-02T09%3A00';
      let polls = 0;
      const seen = serveReport(() => {
        polls++;
        // The server cuts the end to now.
        const to = `2026-10-01T14:0${polls}`;
        const custom = period({ range: 'custom', from: '2026-09-30T09:00', to });
        return view({ filters: { ...view().filters, is_default: false, period: custom } });
      });
      const user = setup();
      renderReport(`/report?${asked}`);
      expect(await screen.findByLabelText(/^To \(/)).toHaveValue('2026-10-02T09:00');
      fireEvent.change(screen.getByLabelText(/^From \(/), {
        target: { value: '2026-09-29T09:00' },
      });

      await act(async () => {
        await vi.advanceTimersByTimeAsync(31_000);
      });
      await waitFor(() => {
        expect(seen.length).toBeGreaterThan(1);
      });
      expect(screen.getByLabelText(/^From \(/)).toHaveValue('2026-09-29T09:00');

      await choose(user, 'Show', 'Blocked only');
      await waitFor(() => {
        expect(seen.at(-1)).toBe(`status=blocked&${asked}`);
      });
    });

    it('says why chosen dates were refused', async () => {
      serveReport(
        view({
          filters: {
            ...view().filters,
            period: period({
              error: {
                code: 'time_range.order',
                text: 'The custom range has to start before it ends.',
                params: {},
                level: 'error',
              },
            }),
          },
        }),
      );
      renderReport('/report?range=custom&from=2026-09-30T15:00&to=2026-09-30T09:00');
      expect(
        await screen.findByText(
          'The custom range has to start before it ends. Showing today instead.',
        ),
      ).toBeInTheDocument();
    });

    const retention = {
      short_from: '2026-09-01T14:00:00Z',
      short_days: 30,
      kept_from: '2025-10-01T14:00:00Z',
      kept_days: 365,
    };

    it('says where the period reaches back past what is kept, and drops the share', async () => {
      serveReport(
        view({
          filters: { ...view().filters, show_routine: true, is_default: false },
          retention,
        }),
      );
      renderReport('/report?range=custom&from=2025-09-01T00:00&to=2025-11-01T00:00&show_routine=1');
      expect(
        await screen.findByText(
          /kept for 30 days, so none from before 09\/01\/2026, 10:00 AM EDT is shown\./,
        ),
      ).toHaveTextContent(
        /Nothing is kept longer than 365 days: the period starts before 10\/01\/2025/,
      );
      expect(screen.getByText('Today: 4 things recorded, 3 blocked.')).toBeInTheDocument();
    });

    it('keeps the share while neither shortly kept kind of row is shown', async () => {
      serveReport(view({ retention: { ...retention, kept_from: null } }));
      renderReport();
      expect(await screen.findByText(/kept for 30 days/)).toBeInTheDocument();
      expect(screen.queryByText(/Nothing is kept longer/)).not.toBeInTheDocument();
      expect(screen.getByText(/3 blocked \(75%\)\./)).toBeInTheDocument();
    });
  });

  describe('what happened', () => {
    it('is one row per site and person: how often, when last, and why', async () => {
      serveReport(
        view({
          rows: [
            row(1, {
              domain: 'games.example',
              reason: 'dns_category_deny',
              blocked_by: { kind: 'category', name: 'Games' },
              device_id: 7,
              device_label: "Ava's tablet",
              times: 14,
              devices: 2,
            }),
            row(2, {
              domain: 'school.example',
              allowed: true,
              approvable: false,
              reason: 'user_domain',
              ts: '2026-09-30T14:05:09Z',
            }),
            row(3, {
              domain: 'ads.example',
              reason: 'dns_native_filter_deny',
              blocked_by: { kind: 'filter_list', name: 'AdGuard DNS filter' },
            }),
          ],
          row_total: 3,
        }),
      );
      renderReport();

      const games = (await screen.findByText('games.example')).closest('li');
      expect(games).toHaveTextContent(
        "games.exampleAva, Ava's tablet and 1 more device. 14 times, the last one today 10:05 AM. The category Games is blocked.Blocked",
      );
      expect(item('games.example').getByRole('link', { name: "Ava's tablet" })).toHaveAttribute(
        'href',
        '/devices/7',
      );
      expect(screen.getByText('school.example').closest('li')).toHaveTextContent(
        /^school\.exampleAva\. Once, yesterday 10:05 AM\. You allowed it for this person\.Allowed$/,
      );
      expect(screen.getByText('ads.example').closest('li')).toHaveTextContent(
        'The filter list AdGuard DNS filter blocks this site.',
      );
      expect(screen.queryByText(/newest/)).not.toBeInTheDocument();
    });

    it('names a device without a child, and an address no device is known by', async () => {
      serveReport(
        view({
          rows: [
            row(1, {
              domain: 'tv.example',
              user_id: null,
              person: null,
              username: 'TV',
              device_id: 9,
              device_label: 'Living room TV',
            }),
            row(2, {
              domain: 'two.example',
              user_id: null,
              person: null,
              username: '(unauthenticated)',
              ip_address: '192.168.1.200',
            }),
            row(3, { domain: 'gone.example', user_id: null, person: null, username: 'chloe' }),
          ],
        }),
      );
      renderReport();

      expect(await screen.findByRole('link', { name: 'Living room TV' })).toHaveAttribute(
        'href',
        '/devices/9',
      );
      const unknown = item('two.example');
      expect(unknown.getByText(/192\.168\.1\.200/)).toBeInTheDocument();
      expect(unknown.getByRole('link', { name: 'Not a known device. Add it?' })).toHaveAttribute(
        'href',
        '/devices',
      );
      // Nobody to allow it for.
      expect(unknown.queryByRole('button')).not.toBeInTheDocument();
      expect(screen.getByText('gone.example').closest('li')).toHaveTextContent('chloe. Once');
    });

    it('opens a show or a video on its own service, and names the page of a site', async () => {
      serveReport(
        view({
          rows: [
            row(1, {
              domain: 'www.crunchyroll.com',
              series_id: 'GR1',
              series_name: 'Space Cooks',
              reason: 'show_not_approved',
              item: { integration: 'crunchyroll', kind: 'show', name: 'Crunchyroll' },
            }),
            row(2, {
              domain: 'www.youtube-nocookie.com',
              series_id: 'vid1',
              reason: 'yt_not_approved',
              approvable: false,
              item: { integration: 'youtube', kind: 'video', name: 'YouTube' },
            }),
            row(3, {
              domain: 'comics.example',
              path: '/one-piece',
              reason: 'path_not_allowed',
              times: 3,
            }),
            row(4, { domain: 'other.example', path: '/a', times: 2, reason: 'some_new_code' }),
          ],
        }),
      );
      renderReport();

      expect(await screen.findByRole('link', { name: 'Space Cooks' })).toHaveAttribute(
        'href',
        'https://www.crunchyroll.com/series/GR1',
      );
      expect(screen.getByText(/, on Crunchyroll/)).toHaveTextContent(
        /^Space Cooks, on Crunchyroll/,
      );
      expect(screen.getByRole('link', { name: 'vid1' })).toHaveAttribute(
        'href',
        'https://www.youtube.com/watch?v=vid1',
      );
      expect(
        item('comics.example/one-piece').getByRole('button', { name: /^Review the page/ }),
      ).toBeVisible();
      // Its times were on several pages, which Each time lists.
      expect(screen.getByText('other.example').closest('li')).toHaveTextContent('some_new_code');
    });

    it("says why something can't be allowed here", async () => {
      serveReport(view({ rows: [row(1, { reason: 'yt_not_approved', approvable: false })] }));
      renderReport();

      expect(await screen.findByText(/This video isn't approved\./)).toHaveTextContent(
        'YouTube videos and channels are approved on Integrations > YouTube.',
      );
      expect(screen.queryByRole('button', { name: /^Allow/ })).not.toBeInTheDocument();
    });

    it('adds rows a few at a time, and says when there are more than the newest', async () => {
      serveReport(
        view({
          rows: Array.from({ length: 30 }, (_, n) =>
            row(n + 1, { domain: `site${String(n)}.example` }),
          ),
          row_total: 412,
        }),
      );
      const user = setup();
      renderReport();

      expect(
        await screen.findByText(
          'The same site for the same child is one row. These are the newest 30 of 412 rows. Choose a person or a shorter time to see others.',
        ),
      ).toBeInTheDocument();
      expect(screen.queryByText('site29.example')).not.toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Show more' }));
      expect(screen.getByText('site29.example')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Show more' })).not.toBeInTheDocument();
    });

    it('lists each time a row stands for, under the same filters', async () => {
      const asked: string[] = [];
      serveReport(view({ rows: [row(8, { times: 201 })] }));
      server.use(
        http.get('/api/v1/report/times', ({ request }) => {
          asked.push(new URL(request.url).searchParams.toString());
          return HttpResponse.json({
            items: [
              row(8, { device_id: 7, device_label: "Ava's tablet", path: '/play' }),
              row(4, { ts: '2026-10-01T13:00:00Z' }),
            ],
            total: 201,
          });
        }),
      );
      const user = setup();
      renderReport('/report?range=24h');
      await user.click(await screen.findByRole('button', { name: 'Each time: blocked.example' }));

      const times = await screen.findByRole('list', { name: 'Each time for blocked.example' });
      expect(
        within(times)
          .getAllByRole('listitem')
          .map((li) => li.textContent),
      ).toEqual(["today 10:05 AM · Ava's tablet · /play", 'today 9:00 AM']);
      expect(screen.getByText('These are the newest 2 of 201 times.')).toBeInTheDocument();
      expect(asked).toEqual(['range=24h&log_id=8']);
    });
  });

  describe('most visited', () => {
    it('says how often, whose, and allows a site one child never got into', async () => {
      serveReport(
        view({
          top_sites: [
            site('school.example', { times: 1214, who: ['Ben', 'Ava', 'TV', 'Laptop', 'Console'] }),
            site('mixed.example', { times: 40, blocked: 12, who: ['Ava', 'Ben'] }),
            site('social.example', { times: 5, blocked: 5, may_open: true }),
            site('once.example', { times: 1, blocked: 1, may_open: true }),
            site('games.example', {
              times: 14,
              blocked: 14,
              allow: row(77, { domain: 'games.example' }),
            }),
          ],
        }),
      );
      const bodies = serveApprove(APPROVED);
      const user = setup();
      renderReport('/report?tab=visited');

      await screen.findByText('school.example');
      expect(
        item('school.example').getByText('1,214 times. Ben, Ava, TV, and 2 more.'),
      ).toBeVisible();
      expect(item('mixed.example').getByText('40 times, 12 blocked. Ava and Ben.')).toBeVisible();
      const social = item('social.example');
      expect(social.getByText('Blocked 5 times. It may open at other times. Ava.')).toBeVisible();
      expect(social.queryByText('Blocked')).not.toBeInTheDocument();
      expect(
        item('once.example').getByText('Blocked once. It may open at other times. Ava.'),
      ).toBeVisible();
      const games = item('games.example');
      expect(games.getByText('Blocked 14 times. Ava.')).toBeVisible();
      expect(games.getByText('Blocked')).toBeVisible();

      await user.click(games.getByRole('button', { name: 'Allow for Ava: games.example' }));
      await waitFor(() => {
        expect(bodies).toEqual([{ log_id: 77, scope: 'user' }]);
      });
    });
  });

  describe('behind the scenes (internal #145, internal #500)', () => {
    const open = (user: ReturnType<typeof setup>, part: RegExp) =>
      user.click(screen.getByRole('button', { name: part }));

    it('says every lookup and what stopped it, with a part for each', async () => {
      serveReport(view());
      const user = setup();
      renderReport('/report?tab=lookups');

      expect(await screen.findByText('12,000 lookups, 2,342 stopped (19.5%)')).toBeInTheDocument();
      expect(
        screen.getByText(
          "Stopped by the filter lists: 1,240. By your own rules: 302. By OptiGate's protections: 800.",
        ),
      ).toBeInTheDocument();

      await open(user, /^Ads, trackers and malware ?1,240 stopped by the filter lists/);
      expect(
        screen.getByText(/1,240 of 11,300 lookups were ads, trackers or malware \(11%\)\./),
      ).toBeVisible();
      expect(
        screen.getByRole('img', {
          name: 'Share of ads, trackers and malware over the time chosen',
        }),
      ).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: /^Stopped most/ })).toBeInTheDocument();

      await open(user, /^Your own rules ?342 stopped by categories, sites and approvals/);
      expect(screen.getByRole('heading', { name: 'What stopped the most' })).toBeInTheDocument();

      await open(user, /^Busiest devices ?Phone and Not a known device/);
      const devices = screen.getByRole('table', { name: 'Busiest devices' });
      expect(within(devices).getByRole('link', { name: 'Phone' })).toHaveAttribute(
        'href',
        '/devices/7',
      );
      expect(within(devices).getByText('1,800')).toBeInTheDocument();

      await open(user, /^Busiest hours/);
      expect(screen.getByText('All the days of the time chosen, added up.')).toBeVisible();
    });

    it("shows the household's names and saved answers, and clears them", async () => {
      serveReport(view());
      const cleared: unknown[] = [];
      server.use(
        http.post('/api/v1/report/dns-cache/clear', async ({ request }) => {
          cleared.push(await request.json());
          return HttpResponse.json({
            notice: {
              code: 'report.dns_cache.cleared',
              text: 'The DNS cache is cleared.',
              params: {},
              level: 'success',
            },
          });
        }),
      );
      const user = setup();
      renderReport('/report?tab=lookups');
      await screen.findByRole('heading', { name: 'Every name looked up' });
      await open(user, /^Whole house/);

      expect(screen.getByText('www.example.org')).toBeVisible();
      expect(screen.getByText('ads.example.com')).toBeVisible();
      expect(screen.getByText('4,321 answers are saved in the DNS server.')).toBeVisible();
      await user.click(screen.getByRole('button', { name: 'Clear saved answers' }));

      expect(await screen.findByText(/The DNS cache is cleared/)).toBeInTheDocument();
      expect(cleared).toEqual([{}]);
    });

    it.each([
      [
        household({ partial: true, from: '2026-09-25T14:05:00Z' }),
        /The DNS server keeps 30 days of statistics, so these names start at 09\/25\/2026, 10:05 AM EDT\./,
      ],
      [
        { available: false, reason: 'unreachable' },
        "Not available: the DNS server isn't answering.",
      ],
      [
        { available: false, reason: 'not_configured' },
        "Not available: OptiGate can't read the DNS server's access key.",
      ],
      [
        { available: false, reason: 'too_old', days: 30 },
        'The DNS server keeps 30 days of statistics, so it has no names for this time.',
      ],
    ] as [DnsHousehold, string | RegExp][])(
      'says what the DNS server has no names for (%o)',
      async (missing, text) => {
        serveReport(view(), activity({ household: missing }));
        const user = setup();
        renderReport('/report?tab=lookups');
        await screen.findByRole('heading', { name: 'Every name looked up' });
        await open(user, /^Whole house/);
        expect(screen.getByText(text)).toBeVisible();
        expect(screen.queryAllByRole('button', { name: 'Clear saved answers' })).toHaveLength(
          missing.available ? 1 : 0,
        );
      },
    );

    it('says from when the lookups were counted', async () => {
      const lastHour = period({ range: '1h', start: '2026-10-01T13:05:00Z', unit: '5min' });
      serveReport(
        view({ filters: { ...view().filters, period: lastHour } }),
        activity({
          traffic: traffic({
            unit: 'hour',
            from: '2026-10-01T13:00:00Z',
            counted_from: '2026-10-01T14:00:00Z',
          }),
        }),
      );
      renderReport('/report?tab=lookups');
      expect(
        await screen.findByText(
          /counted by the hour, so these numbers start at 10\/01\/2026, 9:00 AM EDT\. Counting started 10\/01\/2026, 10:00 AM EDT; nothing earlier/,
        ),
      ).toBeInTheDocument();
    });

    it('says so before counting has started, and when nothing was counted', async () => {
      serveReport(view(), activity({ traffic: traffic({ counted_from: null }) }));
      const { unmount } = renderReport('/report?tab=lookups');
      expect(await screen.findByText(/Counting has not started yet\./)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /^Your own rules/ })).not.toBeInTheDocument();
      unmount();

      const nothing = { count: 0, allowed: 0, unwanted: 0, own_rules: 0, system: 0 };
      serveReport(view(), activity({ traffic: traffic({ lookups: nothing, bars: [] }) }));
      renderReport('/report?tab=lookups');
      expect(await screen.findByText('0 lookups, 0 stopped (0%)')).toBeInTheDocument();
      expect(screen.getByText('Nothing counted in this time.')).toBeInTheDocument();
    });

    it('is asked for only when it is open, with the same filters', async () => {
      const asked: string[] = [];
      serveReport(view());
      server.use(
        http.get('/api/v1/report/dns-activity', ({ request }) => {
          asked.push(new URL(request.url).searchParams.toString());
          return HttpResponse.json(activity());
        }),
      );
      const user = setup();
      renderReport('/report?target=user%3A5&range=24h');
      await screen.findByText('blocked.example');
      expect(asked).toEqual([]);
      await user.click(screen.getByRole('tab', { name: 'Behind the scenes' }));

      await screen.findByRole('heading', { name: 'Every name looked up' });
      expect(asked).toEqual(['target=user%3A5&range=24h']);
    });
  });

  describe('allowing from a row', () => {
    const allow = (user: ReturnType<typeof setup>) =>
      user.click(screen.getByRole('button', { name: /^Allow for Ava/ }));

    it('allows for the person, or for a device nobody has', async () => {
      serveReport(
        view({
          rows: [
            row(1),
            row(2, {
              domain: 'tv.example',
              user_id: null,
              person: null,
              username: 'TV',
              device_id: 9,
              device_label: 'Living room TV',
            }),
          ],
        }),
      );
      const bodies = serveApprove(APPROVED);
      const user = setup();
      renderReport();
      await screen.findByText('blocked.example');
      await allow(user);
      expect(await screen.findByText('Approved blocked.example for ava.')).toBeInTheDocument();
      await user.click(
        screen.getByRole('button', { name: 'Allow for Living room TV: tv.example' }),
      );
      await waitFor(() => {
        expect(bodies).toEqual([
          { log_id: 1, scope: 'user' },
          { log_id: 2, scope: 'device' },
        ]);
      });
    });

    it('a device\'s page and an answer of "Can they open it?" are asked for again', async () => {
      serveReport(view());
      serveApprove(APPROVED);
      const user = setup();
      const { queryClient } = renderReport();
      const pages = [deviceKeys.detail(9), siteCheckKeys.all];
      pages.forEach((key) => queryClient.setQueryData(key, {}));
      await screen.findByText('blocked.example');
      await allow(user);
      await waitFor(() => {
        expect(pages.map((key) => queryClient.getQueryState(key)?.isInvalidated)).toEqual([
          true,
          true,
        ]);
      });
    });

    it('a page of a site is reviewed on that site', async () => {
      serveReport(view({ rows: [row(11, { reason: 'path_not_allowed', path: '/one-piece' })] }));
      serveApprove({ outcome: 'review_path', domain_id: 4, prefill_path: '/one-piece' });
      const user = setup();
      const { router } = renderReport();
      await user.click(await screen.findByRole('button', { name: /^Review the page/ }));

      await screen.findByText('domain page');
      expect(router.state.location.pathname).toBe('/domains/4');
      expect(router.state.location.search).toBe('?prefill_path=%2Fone-piece');
    });

    const WIDEN = {
      outcome: 'confirm_widen',
      host: 'www.tiktok.com',
      parent: 'tiktok.com',
      categories: ['Social Media'],
      label: 'ava',
      label_kind: 'name',
    };

    it('asks before the whole site is allowed, and sends that only when confirmed', async () => {
      serveReport(view({ rows: [row(1, { domain: 'www.tiktok.com', reason: 'dns_hard_deny' })] }));
      const bodies = serveApprove(WIDEN, {
        outcome: 'approved',
        notice: {
          code: 'report.approve.allowed_parent',
          text: 'Allowed all of tiktok.com for ava.',
          params: { parent: 'tiktok.com', who: 'ava' },
          level: 'success',
        },
      });
      const user = setup();
      renderReport();
      await screen.findByText('www.tiktok.com');
      await allow(user);
      const dialog = await screen.findByRole('dialog', { name: 'Allow www.tiktok.com?' });
      expect(dialog).toHaveTextContent(
        'www.tiktok.com is blocked by the category rule for tiktok.com (Social Media)',
      );
      await user.click(
        within(dialog).getByRole('button', { name: 'Allow all of tiktok.com for ava' }),
      );

      expect(await screen.findByText('Allowed all of tiktok.com for ava.')).toBeInTheDocument();
      expect(bodies).toEqual([
        { log_id: 1, scope: 'user' },
        { log_id: 1, scope: 'user', widen_to: 'tiktok.com' },
      ]);
    });

    it('sends nothing more when that question is cancelled', async () => {
      serveReport(view());
      const bodies = serveApprove({ ...WIDEN, categories: [], label_kind: 'everyone' });
      const user = setup();
      renderReport();
      await screen.findByText('blocked.example');
      await allow(user);
      const dialog = await screen.findByRole('dialog');
      expect(dialog).toHaveTextContent('allow all of tiktok.com for everyone');
      await user.click(
        within(dialog).getByRole('button', { name: 'Cancel (keep the request pending)' }),
      );
      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });
      expect(bodies).toHaveLength(1);
    });

    it('a pattern in an Always Allow group shows why and opens the group', async () => {
      serveReport(view());
      serveApprove({
        outcome: 'in_allowlist_group',
        group_id: 3,
        notice: {
          code: 'report.approve.in_group',
          text: '…',
          params: { domain: 'edge-mqtt.facebook.com', group: 'Messenger Kids' },
          level: 'error',
        },
      });
      const user = setup();
      const { router } = renderReport();
      await screen.findByText('blocked.example');
      await allow(user);
      await screen.findByText('allowlist group page');
      expect(router.state.location.pathname).toBe('/allowlist-groups/3');
      expect(
        screen.getByText(/edge-mqtt\.facebook\.com is in the group “Messenger Kids”/),
      ).toBeInTheDocument();
    });

    it('a refusal shows its own reason', async () => {
      serveReport(view());
      serveApprove(
        HttpResponse.json(
          {
            error: {
              code: 'report.approve.unapprovable',
              text: 'server text',
              params: { reason: 'outside_lan' },
            },
          },
          { status: 400 },
        ),
      );
      const user = setup();
      renderReport();
      await screen.findByText('blocked.example');
      await allow(user);
      expect(
        await screen.findByText(
          'This request came from outside your home network, which is never allowed.',
        ),
      ).toBeInTheDocument();
    });
  });

  it('Why? checks a row the DNS server decided, for its device; other rows have none', async () => {
    serveReport(
      view({
        rows: [
          row(1, {
            domain: 'www.tiktok.com',
            reason: 'dns_category_deny',
            device_id: 7,
            device_label: 'Phone',
            device_mac: 'aa:bb:cc:dd:ee:07',
          }),
          row(2, { domain: 'proxy.example', device_id: 7, device_label: 'Phone' }),
        ],
      }),
    );
    const social = { id: 1, name: 'Social Media' };
    const answer: DnsExplanation = {
      name: 'www.tiktok.com',
      qtype: 'A',
      client: { ip: '192.168.1.10', unknown: false, device_id: 7, device_name: 'Phone' },
      policy_version: '1'.repeat(64),
      decision: {
        kind: 'block',
        step: 6,
        reason: 'dns_category_deny',
        block_page: true,
        category: social,
        list: null,
        address: null,
        target: null,
        records: [],
      },
      items: [
        {
          role: 'decided',
          source: 'category',
          category: social,
          entry: 'tiktok.com',
          regex: false,
        },
      ],
      truncated: 0,
    };
    const asked: string[] = [];
    // The second answer waits until the test has seen the reopened dialog checking.
    let releaseSecond: () => void = () => undefined;
    const second = new Promise<undefined>((resolve) => {
      releaseSecond = () => {
        resolve(undefined);
      };
    });
    server.use(
      http.get('/api/v1/dns/explain', async ({ request }) => {
        asked.push(new URL(request.url).searchParams.toString());
        if (asked.length > 1) await second;
        return HttpResponse.json(answer);
      }),
    );
    const user = setup();
    renderReport();
    const why = await screen.findByRole('button', { name: 'Why?: www.tiktok.com' });
    expect(item('proxy.example').queryByRole('button', { name: /^Why/ })).not.toBeInTheDocument();
    await user.click(why);
    const dialog = await screen.findByRole('dialog', { name: 'Check a name' });
    const result = await within(dialog).findByRole('region', { name: 'Check result' });
    expect(result).toHaveTextContent('Decided by category Social Media, entry tiktok.com');
    expect(asked).toEqual(['name=www.tiktok.com&qtype=A&device=7']);
    // Opened again, it asks again rather than showing the answer from before.
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await user.click(why);
    const reopened = await screen.findByRole('dialog', { name: 'Check a name' });
    expect(within(reopened).getByRole('progressbar', { name: 'Checking' })).toBeInTheDocument();
    releaseSecond();
    await within(reopened).findByRole('region', { name: 'Check result' });
    expect(asked).toHaveLength(2);
  });
});
