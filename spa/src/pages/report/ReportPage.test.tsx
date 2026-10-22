import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { EntityLookups } from '@/api/endpoints/lookups';
import type {
  ApproveInput,
  ReportResponse,
  ReportRow,
  ReportTraffic,
} from '@/api/endpoints/report';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { ReportPage } from './ReportPage';

const row = (id: number, over: Partial<ReportRow> = {}): ReportRow => ({
  id,
  ts: '2026-10-01T14:05:09Z',
  approval_requested_at: null,
  username: 'kid1',
  user_id: 5,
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
  outcome: 'blocked_not_assigned',
  outcome_name: null,
  approvable: true,
  asked_from_kids: false,
  ...over,
});

const traffic = (over: Partial<ReportTraffic> = {}): ReportTraffic => ({
  counted_from: '2026-09-20T14:00:00Z',
  unwanted: { count: 1240, regular: 11300, pct: 11 },
  own_rules: { count: 342 },
  daily: [
    { date: '2026-09-30', unwanted: 600, regular: 5300, own_rules: 142 },
    { date: '2026-10-01', unwanted: 640, regular: 6000, own_rules: 200 },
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
    days: 7,
    show_routine: false,
    show_native_blocks: false,
    is_default: true,
    day_options: [1, 7, 14, 30],
  },
  resolver_error: null,
  totals: { total: 4, allowed: 1, blocked: 3, blocked_pct: 75 },
  hidden: { routine: 0, native_blocks: 0 },
  daily: [
    { date: '2026-09-30', allowed: 0, blocked: 1 },
    { date: '2026-10-01', allowed: 1, blocked: 2 },
  ],
  traffic: traffic(),
  top_domains: [{ domain: 'blocked.example', count: 3 }],
  rows: [row(1)],
  row_limit: 200,
  pending: [],
  ...over,
});

const lookups: EntityLookups = {
  users: [{ id: 5, label: 'Alex', username: 'kid1' }],
  groups: [{ id: 2, label: 'TVs', ignored: false }],
  devices: [{ id: 7, label: 'Phone', mac_address: 'aa:bb:cc:dd:ee:07' }],
};

/** Serves the report; returns the query strings it was asked for. */
function serveReport(body: ReportResponse | ((params: URLSearchParams) => ReportResponse)) {
  const seen: string[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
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
      { path: '/report', element: <ReportPage /> },
      { path: '/domains/:domainId', element: <p>domain page</p> },
      { path: '/allowlist-groups/:groupId', element: <p>allowlist group page</p> },
      { path: '/devices', element: <p>devices page</p> },
      { path: '/devices/:deviceId', element: <p>device page</p> },
    ],
    path,
  );

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

describe('ReportPage', () => {
  it('shows totals, charts and the activity table', async () => {
    serveReport(view());
    renderReport();
    await screen.findByRole('heading', { name: 'Recent activity' });
    expect(screen.getByRole('link', { name: /1\s*Allowed/ })).toHaveAttribute(
      'href',
      '/report?status=allowed',
    );
    expect(screen.getByRole('link', { name: /3\s*Blocked/ })).toHaveAttribute(
      'href',
      '/report?status=blocked',
    );
    expect(screen.getByText('75%')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Activity, last 7 days' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Top domains' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: /Time \(EDT\)/ })).toBeInTheDocument();
    const activity = screen.getByRole('row', { name: /blocked\.example/ });
    // 14:05:09Z is 10:05:09 in New York.
    expect(activity).toHaveTextContent('10/01/202610:05:09 AM');
    expect(activity).toHaveTextContent('Blocked: not allowed for this person or device');
    expect(screen.queryByRole('button', { name: 'Clear filters' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Pending approval/ })).not.toBeInTheDocument();
  });

  it('shows the empty text instead of charts and a dash for no blocks', async () => {
    serveReport(
      view({
        totals: { total: 0, allowed: 0, blocked: 0, blocked_pct: 0 },
        daily: [{ date: '2026-10-01', allowed: 0, blocked: 0 }],
        top_domains: [],
        rows: [],
      }),
    );
    renderReport();
    await screen.findByRole('heading', { name: 'Recent activity' });
    expect(card('Activity, last 7 days').getByText('No activity logged yet.')).toBeInTheDocument();
    expect(card('Top domains').getByText('No activity logged yet.')).toBeInTheDocument();
    expect(screen.getByText('--')).toBeInTheDocument();
  });

  it('Apply writes every filter to the URL at once and refetches', async () => {
    const seen = serveReport((params) =>
      view({
        filters: {
          ...view().filters,
          target: params.get('target')
            ? { kind: 'user', id: 5, label: 'Alex', target: 'user:5' }
            : null,
          status: (params.get('status') ?? '') as '' | 'blocked',
          days: Number(params.get('days') ?? '7'),
          show_routine: params.get('show_routine') === '1',
          is_default: params.toString() === '',
        },
      }),
    );
    const user = userEvent.setup();
    const { router } = renderReport('/report?user=kid1');
    await screen.findByRole('heading', { name: 'Recent activity' });
    expect(seen[0]).toBe('user=kid1');
    const filter = card('Filter');
    await user.click(filter.getByRole('combobox', { name: 'Kid, group or device' }));
    await user.click(await screen.findByRole('option', { name: 'Alex (kid)' }));
    await user.click(filter.getByRole('combobox', { name: 'Result' }));
    await user.click(screen.getByRole('option', { name: 'Blocked only' }));
    await user.click(filter.getByRole('combobox', { name: 'Period' }));
    await user.click(screen.getByRole('option', { name: 'Last 30 days' }));
    await user.click(filter.getByRole('checkbox', { name: 'Show ordinary allowed browsing' }));
    await user.click(filter.getByRole('button', { name: 'Apply' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe(
        '?target=user%3A5&status=blocked&days=30&show_routine=1',
      );
    });
    await waitFor(() => {
      expect(seen.at(-1)).toBe('target=user%3A5&status=blocked&days=30&show_routine=1');
    });
    expect(await screen.findByRole('heading', { name: 'Activity, last 30 days' })).toBeVisible();
    // Stat links keep who and days, nothing else.
    expect(screen.getByRole('link', { name: /Allowed/ })).toHaveAttribute(
      'href',
      '/report?target=user%3A5&days=30&status=allowed',
    );
    await user.click(screen.getByRole('link', { name: 'Clear filters' }));
    await waitFor(() => {
      expect(router.state.location.search).toBe('');
    });
  });

  it('device cell links the device, or offers to add an unknown IP', async () => {
    serveReport(
      view({
        rows: [
          row(1, { device_id: 7, device_label: 'Phone', device_mac: 'aa:bb:cc:dd:ee:07' }),
          row(2, {
            domain: 'two.example',
            user_id: null,
            username: '?',
            ip_address: '192.168.1.200',
          }),
          row(3, { domain: 'three.example' }),
        ],
      }),
    );
    renderReport();
    const phone = await screen.findByRole('row', { name: /blocked\.example/ });
    expect(within(phone).getByRole('link', { name: 'Phone' })).toHaveAttribute(
      'href',
      '/devices/7',
    );
    expect(phone).toHaveTextContent('aa:bb:cc:dd:ee:07');
    const unknown = screen.getByRole('row', { name: /two\.example/ });
    expect(unknown).toHaveTextContent('192.168.1.200');
    expect(
      within(unknown).getByRole('link', { name: 'Not a known device — add it?' }),
    ).toHaveAttribute('href', '/devices');
    expect(screen.getByRole('row', { name: /three\.example/ })).toHaveTextContent('—');
  });

  it('shows resolved show names, paths and the raw code for an unknown reason', async () => {
    serveReport(
      view({
        rows: [
          row(1, {
            series_id: 'GR1',
            series_name: 'Solo Leveling',
            reason: 'show_not_approved',
            item: { integration: 'crunchyroll', kind: 'show' },
          }),
          row(3, {
            domain: 'www.youtube-nocookie.com',
            series_id: 'vid1',
            series_name: 'A video',
            reason: 'yt_not_approved',
            item: { integration: 'youtube', kind: 'video' },
          }),
          row(2, {
            domain: 'comics.example',
            path: '/one-piece',
            reason: 'some_new_code',
            outcome: null,
          }),
        ],
      }),
    );
    renderReport();
    const show = await screen.findByRole('row', { name: /Solo Leveling/ });
    expect(show).toHaveTextContent('GR1');
    // Each opens on its own service (internal #228).
    expect(await within(show).findByRole('link', { name: 'Solo Leveling' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/GR1',
    );
    expect(
      within(screen.getByRole('row', { name: /A video/ })).getByRole('link', { name: 'A video' }),
    ).toHaveAttribute('href', 'https://www.youtube.com/watch?v=vid1');
    const path = screen.getByRole('row', { name: /comics\.example/ });
    expect(path).toHaveTextContent('/one-piece');
    expect(path).toHaveTextContent('some_new_code');
  });

  describe('the Result message (internal #144)', () => {
    it('says who blocked it, and keeps how as the detail', async () => {
      serveReport(
        view({
          rows: [
            row(1, { reason: 'show_not_approved', outcome: 'blocked_crunchyroll' }),
            row(2, {
              domain: 'games.example',
              reason: 'dns_hard_deny',
              outcome: 'blocked_category',
              outcome_name: 'Games',
            }),
            row(3, {
              domain: 'ads.example',
              reason: 'dns_native_filter_deny',
              outcome: 'blocked_adguard',
              outcome_name: 'AdGuard DNS filter',
            }),
            row(4, {
              domain: 'tv.example',
              reason: 'dns_category_deny',
              outcome: 'blocked_category',
            }),
          ],
        }),
      );
      renderReport();

      const show = await screen.findByText('Blocked via Crunchyroll integration');
      expect(show).toHaveAttribute(
        'title',
        "this specific show hasn't been approved for this user",
      );
      expect(screen.getByText('Blocked due to category Games')).toBeInTheDocument();
      expect(screen.getByText('Blocked by AdGuard')).toHaveAttribute(
        'title',
        expect.stringContaining('(list: AdGuard DNS filter)'),
      );
      expect(screen.getByText('Blocked due to a category')).toBeInTheDocument();
    });

    it('says how an allowed request was allowed', async () => {
      serveReport(
        view({
          rows: [row(1, { allowed: true, reason: 'user_domain', outcome: 'allowed_rule' })],
        }),
      );
      renderReport();

      expect(await screen.findByText('Allowed by your rules')).toBeInTheDocument();
    });
  });

  describe('the traffic figures (internal #145)', () => {
    it('shows the unwanted share and what the rules blocked', async () => {
      serveReport(view());
      renderReport();

      await screen.findByRole('heading', { name: 'Unwanted traffic' });
      const unwanted = card('Unwanted traffic');
      expect(unwanted.getByText('11%')).toBeInTheDocument();
      expect(
        unwanted.getByText(/1,240 of 11,300 DNS lookups were ads, trackers or malware\./),
      ).toBeInTheDocument();
      expect(unwanted.getByRole('img', { name: 'Unwanted share per day' })).toBeInTheDocument();
      expect(card('Blocked by your own rules').getByText('342')).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'What your rules blocked' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Top unwanted domains' })).toBeInTheDocument();
      expect(screen.getByRole('heading', { name: 'Busiest hours' })).toBeInTheDocument();
      expect(screen.queryByText(/Counting started/)).not.toBeInTheDocument();
    });

    it('says when counting started inside the period', async () => {
      serveReport(view({ traffic: traffic({ counted_from: '2026-10-01T14:00:00Z' }) }));
      renderReport();

      expect(
        await screen.findByText(/Counting started 10\/01\/2026, 10:00 AM EDT; nothing earlier/),
      ).toBeInTheDocument();
    });

    it('shows a dash and the empty text when nothing was counted in the period', async () => {
      serveReport(
        view({
          traffic: traffic({
            unwanted: { count: 0, regular: 0, pct: null },
            own_rules: { count: 0 },
            by_rule: [],
            top_unwanted: [],
            hours: Array.from({ length: 24 }, (_, hour) => ({ hour, allowed: 0, blocked: 0 })),
          }),
        }),
      );
      renderReport();

      await screen.findByRole('heading', { name: 'Unwanted traffic' });
      const unwanted = card('Unwanted traffic');
      expect(unwanted.getByText('--')).toBeInTheDocument();
      for (const title of ['What your rules blocked', 'Top unwanted domains', 'Busiest hours']) {
        expect(card(title).getByText('Nothing counted in this period.')).toBeInTheDocument();
      }
    });

    it('says so before counting has started', async () => {
      serveReport(view({ traffic: traffic({ counted_from: null }) }));
      renderReport();

      expect(await screen.findByText(/Counting has not started yet\./)).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', { name: 'Blocked by your own rules' }),
      ).not.toBeInTheDocument();
    });
  });

  describe('what the two switches hide (internal #144)', () => {
    it('says how many rows each one is hiding', async () => {
      serveReport(view({ hidden: { routine: 412, native_blocks: 1 } }));
      renderReport();

      expect(
        await screen.findByText(/412 ordinary allowed lookups are not shown\./),
      ).toBeInTheDocument();
      expect(
        screen.getByText(/1 ad or tracker blocked by AdGuard is not shown\./),
      ).toBeInTheDocument();
    });

    it('says nothing when nothing is hidden', async () => {
      serveReport(view());
      renderReport();

      await screen.findByRole('row', { name: /blocked\.example/ });
      expect(screen.queryByText(/not shown/)).not.toBeInTheDocument();
    });
  });

  it('marks unapprovable blocks and offers nothing for allowed rows', async () => {
    serveReport(
      view({
        rows: [
          row(1, { reason: 'blocked_shape', approvable: false }),
          row(2, { domain: 'ok.example', allowed: true, reason: 'user_domain', approvable: false }),
        ],
      }),
    );
    renderReport();
    const blocked = await screen.findByRole('row', { name: /blocked\.example/ });
    const label = within(blocked).getByText('not approvable');
    expect(label).toHaveAttribute('title', expect.stringContaining('by design'));
    expect(within(blocked).queryByRole('button')).not.toBeInTheDocument();
    expect(
      within(screen.getByRole('row', { name: /ok\.example/ })).queryByRole('button'),
    ).not.toBeInTheDocument();
  });

  it('approves a kid row and a device-only row with the right scope', async () => {
    serveReport(
      view({
        rows: [
          row(1),
          row(2, {
            domain: 'tv.example',
            user_id: null,
            username: 'Living room TV',
            device_id: 9,
            device_label: 'Living room TV',
          }),
        ],
      }),
    );
    const bodies = serveApprove({
      outcome: 'approved',
      notice: {
        code: 'report.approve.domain_done',
        text: 'Approved blocked.example for kid1.',
        params: { domain: 'blocked.example', who: 'kid1' },
        level: 'success',
      },
    });
    const user = userEvent.setup();
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Approve for kid1' }));
    expect(await screen.findByText('Approved blocked.example for kid1.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Approve for Living room TV' }));
    await waitFor(() => {
      expect(bodies).toEqual([
        { log_id: 1, scope: 'user' },
        { log_id: 2, scope: 'device' },
      ]);
    });
  });

  it('pending card: independent of the filter, with Review path, Approve, everyone and Dismiss', async () => {
    serveReport(
      view({
        filters: { ...view().filters, status: 'allowed', is_default: false },
        rows: [],
        pending: [
          row(10, { approval_requested_at: '2026-10-01T23:30:00Z', domain: 'new.example' }),
          row(11, {
            approval_requested_at: '2026-10-01T22:00:00Z',
            domain: 'comics.example',
            reason: 'path_not_allowed',
            path: '/one-piece?page=2',
          }),
        ],
      }),
    );
    const bodies = serveApprove(
      {
        outcome: 'approved',
        notice: {
          code: 'report.approve.domain_done_everyone',
          text: 'Approved new.example for everyone.',
          params: { domain: 'new.example' },
          level: 'success',
        },
      },
      { outcome: 'review_path', domain_id: 4, prefill_path: '/one-piece' },
    );
    const dismissed: unknown[] = [];
    server.use(
      http.post('/api/v1/report/dismiss', async ({ request }) => {
        dismissed.push(await request.json());
        return HttpResponse.json({
          notice: { code: 'report.dismiss.done', text: 'Dismissed.', params: {}, level: 'success' },
        });
      }),
    );
    const user = userEvent.setup();
    const { router } = renderReport('/report?status=allowed');
    const pending = await screen.findByRole('table', { name: 'Pending approval requests' });
    expect(screen.getByRole('heading', { name: 'Pending approval requests (2)' })).toBeVisible();
    expect(within(pending).getByRole('columnheader', { name: /Requested \(EDT\)/ })).toBeVisible();
    const first = within(pending).getByRole('row', { name: /new\.example/ });
    // 23:30Z is 19:30 in New York.
    expect(first).toHaveTextContent('10/01/20267:30:00 PM');
    const second = within(pending).getByRole('row', { name: /comics\.example/ });
    expect(within(second).queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await user.click(within(first).getByRole('button', { name: 'Dismiss' }));
    const toast = await screen.findByRole('alert');
    expect(toast).toHaveTextContent('Dismissed.');
    expect(dismissed).toEqual([{ log_id: 10 }]);
    expect(router.state.location.search).toBe('?status=allowed'); // the filter stays
    // Notices queue; close this one so the next shows.
    await user.click(within(toast).getByRole('button', { name: 'Close' }));
    await user.click(within(first).getByRole('button', { name: 'Approve for everyone' }));
    expect(await screen.findByText('Approved new.example for everyone.')).toBeInTheDocument();
    await user.click(within(second).getByRole('button', { name: 'Review path' }));
    await screen.findByText('domain page');
    expect(router.state.location.pathname).toBe('/domains/4');
    expect(router.state.location.search).toBe('?prefill_path=%2Fone-piece');
    expect(bodies).toEqual([
      { log_id: 10, scope: 'global' },
      { log_id: 11, scope: 'user' },
    ]);
  });

  it('a parent-category block asks to widen; confirming re-posts with widen_to', async () => {
    serveReport(view({ rows: [row(1, { domain: 'www.tiktok.com', reason: 'dns_hard_deny' })] }));
    const bodies = serveApprove(
      {
        outcome: 'confirm_widen',
        host: 'www.tiktok.com',
        parent: 'tiktok.com',
        categories: ['Social Media'],
        label: 'kid1',
        label_kind: 'name',
      },
      {
        outcome: 'approved',
        notice: {
          code: 'report.approve.allowed_parent',
          text: 'Allowed all of tiktok.com for kid1.',
          params: { parent: 'tiktok.com', who: 'kid1' },
          level: 'success',
        },
      },
    );
    const user = userEvent.setup();
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Approve for kid1' }));
    const dialog = await screen.findByRole('dialog', { name: 'Allow www.tiktok.com?' });
    expect(dialog).toHaveTextContent(
      'www.tiktok.com is blocked by the category rule for tiktok.com (Social Media)',
    );
    await user.click(
      within(dialog).getByRole('button', { name: 'Allow all of tiktok.com for kid1' }),
    );
    expect(await screen.findByText('Allowed all of tiktok.com for kid1.')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(bodies).toEqual([
      { log_id: 1, scope: 'user' },
      { log_id: 1, scope: 'user', widen_to: 'tiktok.com' },
    ]);
  });

  it('pending card: says when a site was asked about on the Kids Dashboard and not visited', async () => {
    serveReport(
      view({
        pending: [
          row(1, {
            domain: 'asked.example',
            asked_from_kids: true,
            approval_requested_at: '2026-10-01T23:30:00Z',
          }),
          row(2, { domain: 'visited.example', approval_requested_at: '2026-10-01T23:31:00Z' }),
        ],
      }),
    );
    renderReport();

    const card = within(await screen.findByRole('table', { name: 'Pending approval requests' }));
    expect(card.getAllByText('Asked from the Kids Dashboard, not visited')).toHaveLength(1);
    expect(card.getByText('visited.example')).toBeInTheDocument();
  });

  it('cancelling the widen dialog sends nothing more', async () => {
    serveReport(view({ pending: [row(1, { approval_requested_at: '2026-10-01T23:30:00Z' })] }));
    const bodies = serveApprove({
      outcome: 'confirm_widen',
      host: 'www.tiktok.com',
      parent: 'tiktok.com',
      categories: [],
      label: 'everyone',
      label_kind: 'everyone',
    });
    const user = userEvent.setup();
    renderReport();
    const pending = await screen.findByRole('table', { name: 'Pending approval requests' });
    await user.click(within(pending).getByRole('button', { name: 'Approve for everyone' }));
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
    serveReport(
      view({ rows: [row(1, { domain: 'edge-mqtt.facebook.com', reason: 'dns_hard_deny' })] }),
    );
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
    const user = userEvent.setup();
    const { router } = renderReport();
    await user.click(await screen.findByRole('button', { name: 'Approve for kid1' }));
    await screen.findByText('allowlist group page');
    expect(router.state.location.pathname).toBe('/allowlist-groups/3');
    expect(
      screen.getByText(/edge-mqtt\.facebook\.com is in the group “Messenger Kids”/),
    ).toBeInTheDocument();
  });

  it('an unapprovable refusal shows the specific reason', async () => {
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
    const user = userEvent.setup();
    renderReport();
    await user.click(await screen.findByRole('button', { name: 'Approve for kid1' }));
    expect(
      await screen.findByText(
        'This request came from outside the local network, which is never allowed.',
      ),
    ).toBeInTheDocument();
  });

  it('shows the resolver banner', async () => {
    serveReport(view({ resolver_error: 'HTTP 401' }));
    renderReport();
    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent(
      'Crunchyroll metadata lookups are currently failing (HTTP 401)',
    );
  });
});
