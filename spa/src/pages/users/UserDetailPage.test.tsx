import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AssignedDomain, UserDetail } from '@/api/endpoints/users';
import type { Paginated } from '@/api/types';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { UserDetailPage } from './UserDetailPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

function detail(over: Partial<UserDetail> = {}): UserDetail {
  return {
    user: { id: 1, username: 'kid1', display_name: 'Alex', paused_at: null },
    active_schedules: [],
    schedules: [],
    schedule_gaps: [],
    active_override: null,
    override_schedules: [],
    pause: { pausable_device_count: 0, paused_device_count: 0 },
    devices: [],
    global_domains: [],
    shows: [],
    other_approved_shows: [],
    blocked_categories: [],
    ...over,
  };
}

function domains(page: number, total: number): Paginated<AssignedDomain> {
  const items = Array.from({ length: Math.min(50, total - (page - 1) * 50) }, (_, i) => ({
    pattern: `d${(page - 1) * 50 + i}\\.example`,
    pattern_display: `d${(page - 1) * 50 + i}.example`,
    is_regex: false,
    mode: 'splice' as const,
  }));
  return {
    items,
    page: {
      page,
      per_page: 50,
      total,
      total_pages: Math.ceil(total / 50) || 1,
      per_page_options: [25, 50],
    },
  };
}

function serve(body: UserDetail, total = 0) {
  const domainRequests: string[] = [];
  server.use(
    http.get('/api/v1/users/1', () => HttpResponse.json(body)),
    http.get('/api/v1/users/1/domains', ({ request }) => {
      const url = new URL(request.url);
      domainRequests.push(url.search);
      return HttpResponse.json(domains(Number(url.searchParams.get('page') ?? '1'), total));
    }),
  );
  return domainRequests;
}

function render() {
  return renderPage(<UserDetailPage />, { path: '/users/1', pattern: '/users/:userId' });
}

function card(title: RegExp | string) {
  const heading = screen.getByRole('heading', { name: title });
  const root = heading.closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error(`no card for ${String(title)}`);
  return within(root);
}

describe('UserDetailPage', () => {
  it('a 404 says so and links back to the list', async () => {
    server.use(
      http.get('/api/v1/users/1', () =>
        HttpResponse.json(
          { error: { code: 'users.not_found', text: 'That user no longer exists.' } },
          { status: 404 },
        ),
      ),
    );
    render();
    expect(await screen.findByText('That user no longer exists.')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /All users/ })[0]).toHaveAttribute('href', '/users');
  });

  it('a person with nothing yet: the empty hints, and the shift card says why it is empty', async () => {
    serve(detail());
    render();
    expect(await screen.findByRole('heading', { name: /Alex/, level: 1 })).toHaveTextContent(
      'Alex (kid1)',
    );
    expect(card('Active right now').getByText(/Nothing active right now/)).toBeInTheDocument();
    expect(card('Schedules (0)').getByText(/No schedules apply to Alex/)).toBeInTheDocument();
    // Never hidden: with nothing to shift to it explains and links to Schedules.
    const shift = card('Shift mode now');
    expect(shift.getByText(/No schedule is assigned to Alex yet/)).toBeInTheDocument();
    expect(shift.getByRole('link', { name: 'Schedules' })).toHaveAttribute('href', '/schedules');
    expect(shift.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Active override' })).not.toBeInTheDocument();
    const pause = card('Pause the internet');
    expect(pause.getByText(/Alex has no devices assigned yet/)).toBeInTheDocument();
    expect(pause.getByRole('link', { name: 'Devices' })).toHaveAttribute('href', '/devices');
    expect(pause.queryByRole('button')).not.toBeInTheDocument();
    expect(card('Devices (0)').getByText('No devices assigned.')).toBeInTheDocument();
    expect(await screen.findByText(/No per-user sites assigned/)).toBeInTheDocument();
    expect(card(/Global sites/).getByText('No global sites configured.')).toBeInTheDocument();
    // No other shows anywhere: no picker.
    const shows = card(/Approved Crunchyroll shows/);
    expect(shows.queryByRole('combobox')).not.toBeInTheDocument();
    expect(shows.getByText('No shows approved yet.')).toBeInTheDocument();
  });

  it('schedules: links carry from=user, window labels, via lines, chips and gaps', async () => {
    serve(
      detail({
        active_schedules: [{ id: 5, name: 'School', lockout_all: true }],
        schedules: [
          {
            id: 5,
            name: 'School',
            time_zone: 'America/New_York',
            lockout_all: false,
            is_fallback: true,
            is_global: false,
            category_count: 3,
            windows: [
              { days: ['mon', 'tue', 'wed', 'thu', 'fri'], start_time: '08:00', end_time: '15:00' },
            ],
            via: [{ kind: 'assigned' }, { kind: 'device', device_name: 'iPad' }],
            targets: { everyone: false, users: [{ id: 1, name: 'Alex' }], groups: [], devices: [] },
            on_now: true,
            until: '2026-09-28T19:00:00Z',
            shifted: false,
            category_ids: [1, 2, 3],
          },
        ],
        blocked_categories: [
          {
            category: { id: 2, name: 'Games' },
            schedule_id: null,
            via: [{ kind: 'assigned' }],
            now: true,
            until: null,
            note: null,
          },
          {
            category: { id: 3, name: 'Social' },
            schedule_id: null,
            via: [{ kind: 'everyone' }],
            now: true,
            until: null,
            note: null,
          },
          {
            category: { id: 2, name: 'Games' },
            schedule_id: 5,
            via: [{ kind: 'assigned' }],
            now: true,
            until: null,
            note: null,
          },
          {
            category: { id: 4, name: 'Huge' },
            schedule_id: 5,
            via: [{ kind: 'assigned' }],
            now: true,
            until: null,
            note: 'too_large',
          },
        ],
        schedule_gaps: [
          {
            kind: 'user',
            id: 1,
            label: 'Alex',
            gaps: [{ start: '2026-09-29T00:00:00Z', end: '2026-09-29T00:30:00Z' }],
          },
        ],
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Schedules (1)' });
    expect(card('Active right now').getByText('full lockout')).toBeInTheDocument();
    const schedules = card('Schedules (1)');
    expect(schedules.getByRole('link', { name: 'School' })).toHaveAttribute(
      'href',
      '/schedules/5?from=user:1',
    );
    const row = schedules.getByRole('row', { name: /School/ });
    expect(row).toHaveTextContent('Mon–Fri 8:00 AM–3:00 PM');
    expect(row).toHaveTextContent('America/New_York');
    // The categories each schedule blocks are named, not counted (internal #256).
    expect(within(row).getByRole('link', { name: 'Games' })).toHaveAttribute(
      'href',
      '/categories/2?from=user:1',
    );
    expect(row).toHaveTextContent('Huge(not enforced)');
    // One line for what is blocked at all times; "assigned" goes unsaid.
    const alwaysLine = schedules.getByText('Blocked at all times:').closest('p');
    if (!(alwaysLine instanceof HTMLElement)) throw new Error('no line');
    expect(
      within(alwaysLine)
        .getAllByRole('link')
        .map((a) => a.textContent),
    ).toEqual(['Games', 'Social']);
    expect(alwaysLine).toHaveTextContent('Social(Everyone)');
    expect(alwaysLine).not.toHaveTextContent('Assigned to them');
    // No separate Categories card on the person page.
    expect(screen.queryByRole('heading', { name: /^Categories/ })).toBeNull();
    expect(within(row).getByText('fallback').closest('.MuiChip-root')).toHaveAttribute(
      'title',
      'Applies only while none of their other schedules is active',
    );
    expect(row).toHaveTextContent('Assigned to them');
    expect(row).toHaveTextContent('Device iPad');
    expect(within(row).getByText('Active now')).toBeInTheDocument();
    expect(row).toHaveTextContent(/until .*3:00 PM/);
    expect(schedules.getByText(/No schedule active/).closest('p')).toHaveTextContent(
      'No schedule active Mon 8:00 PM–8:30 PM EDT -- only the household-wide categories apply to Alex then.',
    );
  });

  it('shift mode card when a schedule targets them; override card replaces it', async () => {
    serve(detail({ override_schedules: [{ id: 5, name: 'School' }] }));
    const first = render();
    expect(await screen.findByRole('heading', { name: 'Shift mode now' })).toBeInTheDocument();
    expect(
      card('Shift mode now').getByText(/Force a schedule active for Alex/),
    ).toBeInTheDocument();
    first.unmount();

    const cancels: string[] = [];
    server.use(
      http.delete('/api/v1/schedule-overrides/:id', ({ params }) => {
        cancels.push(String(params.id));
        return notice('overrides.cancel.done', 'Override cancelled -- normal schedule resumed.');
      }),
    );
    serve(
      detail({
        override_schedules: [{ id: 5, name: 'School' }],
        active_override: { id: 9, schedule_name: 'Free Time', expires_at: '2026-09-29T20:00:00Z' },
      }),
    );
    render();
    const override = await screen.findByRole('heading', { name: 'Active override' });
    expect(screen.queryByRole('heading', { name: 'Shift mode now' })).not.toBeInTheDocument();
    const body = card('Active override');
    expect(override).toBeInTheDocument();
    expect(body.getByText(/is forced active until/).closest('p')).toHaveTextContent(
      'Free Time is forced active until 09/29/2026, 4:00 PM EDT -- every other schedule that would normally apply to Alex is suppressed until then.',
    );
    await userEvent.click(body.getByRole('button', { name: 'Cancel override' }));
    await waitFor(() => {
      expect(cancels).toEqual(['9']);
    });
  });

  it('pause card: counts, paused-since, confirm before pausing, resume', async () => {
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/users/1/pause', () => {
        calls.push('pause');
        return notice('users.pause.done', 'Paused the internet for 2 devices.');
      }),
      http.post('/api/v1/users/1/resume', () => {
        calls.push('resume');
        return notice('users.resume.done', 'Resumed 1 device.');
      }),
    );
    serve(
      detail({
        user: { id: 1, username: 'kid1', display_name: 'Alex', paused_at: '2026-09-29T12:00:00Z' },
        pause: { pausable_device_count: 2, paused_device_count: 1 },
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Pause the internet' });
    const pause = card('Pause the internet');
    expect(pause.getByText(/Pauses every device assigned to Alex/)).toHaveTextContent(
      '(2 devices, 1 currently paused)',
    );
    expect(pause.getByText(/is paused/).closest('p')).toHaveTextContent(
      'Alex is paused since 09/29/2026, 8:00 AM EDT, including any new device',
    );
    await userEvent.click(pause.getByRole('button', { name: "Pause Alex's internet" }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Pause the internet for all of Alex’s devices?');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Continue' }));
    await waitFor(() => {
      expect(calls).toEqual(['pause']);
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await userEvent.click(pause.getByRole('button', { name: 'Resume' }));
    await waitFor(() => {
      expect(calls).toEqual(['pause', 'resume']);
    });
  });

  it('devices: link carries from=user, status chips', async () => {
    serve(
      detail({
        devices: [
          { id: 7, mac_address: 'aa:bb:cc:dd:ee:01', label: 'iPad', ignored: false, paused: false },
          { id: 8, mac_address: 'aa:bb:cc:dd:ee:02', label: null, ignored: false, paused: true },
          { id: 9, mac_address: 'aa:bb:cc:dd:ee:03', label: null, ignored: true, paused: false },
        ],
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Devices (3)' });
    const devices = card('Devices (3)');
    expect(devices.getByRole('link', { name: 'aa:bb:cc:dd:ee:01' })).toHaveAttribute(
      'href',
      '/devices/7?from=user:1',
    );
    expect(devices.getByText('Active')).toBeInTheDocument();
    expect(devices.getByText('Paused')).toBeInTheDocument();
    expect(devices.getByText('Ignored')).toBeInTheDocument();
  });

  it('global sites: pattern, regex chip, mode and note', async () => {
    serve(
      detail({
        global_domains: [
          {
            pattern: '^cdn[0-9]+\\.example$',
            pattern_display: '^cdn[0-9]+\\.example$',
            is_regex: true,
            mode: 'trusted',
            note: 'Fonts',
          },
        ],
      }),
    );
    render();
    await screen.findByRole('heading', { name: /Global sites/ });
    const global = card('Global sites (apply to everyone, 1)');
    const row = global.getByRole('row', { name: /cdn/ });
    expect(within(row).getByText('regex')).toBeInTheDocument();
    expect(within(row).getByText('trusted')).toBeInTheDocument();
    expect(within(row).getByText('Fonts')).toBeInTheDocument();
    expect(global.getByRole('link', { name: 'Domains' })).toHaveAttribute('href', '/domains');
  });

  it('a short assigned-sites list has no pagination', async () => {
    serve(detail(), 3);
    render();
    expect(await screen.findByText('d2.example')).toBeInTheDocument();
    expect(
      card('Assigned sites (3)').queryByRole('button', { name: /next page/i }),
    ).not.toBeInTheDocument();
  });

  it('assigned sites paginate with their own state', async () => {
    const requests = serve(detail(), 60);
    render();
    expect(await screen.findByText('d0.example')).toBeInTheDocument();
    const sites = card('Assigned sites (60)');
    await userEvent.click(sites.getByRole('button', { name: /next page/i }));
    expect(await sites.findByText('d50.example')).toBeInTheDocument();
    expect(requests.at(-1)).toContain('page=2');
  });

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
    serve(
      detail({
        shows: [{ series_id: 'GMINE', series_name: 'Mine' }],
        other_approved_shows: [{ series_id: 'GKNOWN', series_name: 'Known' }],
      }),
    );
    render();
    await screen.findByRole('heading', { name: 'Approved Crunchyroll shows (1)' });
    const shows = card('Approved Crunchyroll shows (1)');
    expect(await shows.findByRole('link', { name: 'Mine' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/GMINE',
    );
    await userEvent.click(shows.getByRole('combobox', { name: /Already approved/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'Known' }));
    await userEvent.type(
      shows.getByLabelText('Paste a new Crunchyroll series URL'),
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
    serve(detail());
    render();
    await screen.findByRole('heading', { name: 'Approved Crunchyroll shows (0)' });
    const shows = card('Approved Crunchyroll shows (0)');
    await userEvent.type(shows.getByLabelText('Paste a new Crunchyroll series URL'), 'x');
    await userEvent.click(shows.getByRole('button', { name: 'Approve show' }));
    expect(
      await shows.findByText(/doesn't look like a Crunchyroll series URL/),
    ).toBeInTheDocument();
  });

  it('change password: required, then PUT', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/users/1/password', async ({ request }) => {
        sent.push(await request.json());
        return notice('users.password.done', 'Password updated.');
      }),
    );
    serve(detail());
    render();
    await screen.findByRole('heading', { name: 'Change password' });
    const form = card('Change password');
    await userEvent.click(form.getByRole('button', { name: 'Update password' }));
    expect(await form.findByText('Required')).toBeInTheDocument();
    await userEvent.type(form.getByLabelText('New password'), 's3cret');
    await userEvent.click(form.getByRole('button', { name: 'Update password' }));
    await waitFor(() => {
      expect(sent).toEqual([{ password: 's3cret' }]);
    });
    expect(await screen.findByText('Password updated.')).toBeInTheDocument();
  });
});
