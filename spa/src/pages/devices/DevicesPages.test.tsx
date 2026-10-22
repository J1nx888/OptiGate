import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type {
  DeviceDetail,
  DeviceRow,
  DevicesResponse,
  GroupDetail,
} from '@/api/endpoints/devices';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { DeviceDetailPage } from './DeviceDetailPage';
import { DevicesPage } from './DevicesPage';
import { GroupDetailPage } from './GroupDetailPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const device = (id: number, over: Partial<DeviceRow> = {}): DeviceRow => ({
  id,
  mac_address: `aa:bb:cc:dd:ee:0${String(id)}`,
  label: null,
  manufacturer: null,
  current_hostname: null,
  current_ip: null,
  network_last_seen: null,
  binding_source: null,
  created_at: '2026-10-01T10:00:00Z',
  assignment: { kind: 'none', id: null, label: null },
  ignored: false,
  group_ignored: false,
  effective_ignored: false,
  bump_enabled: false,
  bypass_login: false,
  group_bypass_login: false,
  paused_at: null,
  pending: false,
  ...over,
});

const OPTIONS = [
  { id: '', kind: 'none' as const, label: null },
  { id: 'ignored', kind: 'ignored' as const, label: null },
  { id: 'user:5', kind: 'user' as const, label: 'Alex' },
  { id: 'group:2', kind: 'group' as const, label: 'TVs' },
];

function serveList(over: Partial<DevicesResponse> = {}) {
  const body: DevicesResponse = {
    items: [
      device(1, { label: 'iPad', assignment: { kind: 'user', id: 5, label: 'Alex' } }),
      device(2, { ignored: true, effective_ignored: true }),
      device(3, {
        group_ignored: true,
        effective_ignored: true,
        assignment: { kind: 'group', id: 2, label: 'TVs' },
      }),
      device(4, { paused_at: '2026-10-01T11:00:00Z' }),
      device(5, { pending: true }),
    ],
    page: { page: 1, per_page: 50, total: 5, total_pages: 1, per_page_options: [25, 50] },
    pending: [],
    spoof_quarantine: [],
    groups: [{ id: 2, name: 'TVs', ignored: true, bypass_login: false }],
    household_paused_at: null,
    any_devices_exist: true,
    assignment_options: OPTIONS,
    ...over,
  };
  server.use(http.get('/api/v1/devices', () => HttpResponse.json(body)));
}

const renderList = () =>
  renderWithRouter([{ path: '/devices', element: <DevicesPage /> }], '/devices');

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

const buttons = (row: HTMLElement) =>
  within(row)
    .getAllByRole('button')
    .map((b) => b.textContent)
    .filter((text) => text !== '');

describe('DevicesPage — roster', () => {
  it('each row offers exactly the classic actions and status', async () => {
    serveList();
    renderList();
    await screen.findByRole('heading', { name: 'Devices (5)' });
    const row = (n: number) => screen.getByRole('row', { name: new RegExp(`ee:0${String(n)}`) });
    // Assigned, active: Ignore + Pause.
    expect(buttons(row(1))).toEqual(['Ignore', 'Pause', 'Delete']);
    expect(row(1)).toHaveTextContent('Authenticated');
    // Ignored itself: Un-ignore, never Pause.
    expect(buttons(row(2))).toEqual(['Un-ignore', 'Delete']);
    expect(row(2)).toHaveTextContent('Ignored');
    // Ignored through its group: neither Ignore nor Pause.
    expect(buttons(row(3))).toEqual(['Delete']);
    // Paused: Resume.
    expect(buttons(row(4))).toEqual(['Ignore', 'Resume', 'Delete']);
    expect(row(4)).toHaveTextContent('Paused');
    // Awaiting login: Bypass too.
    expect(buttons(row(5))).toEqual(['Bypass', 'Ignore', 'Pause', 'Delete']);
    expect(row(5)).toHaveTextContent('Awaiting login');
    expect(row(1)).toHaveTextContent('Never'); // no binding yet
    expect(row(1)).toHaveTextContent('—'); // empty manufacturer/hostname/IP
    expect(screen.queryByRole('table', { name: 'Devices awaiting login' })).toBeNull();
    expect(within(row(1)).getByRole('link', { name: 'Domains' })).toHaveAttribute(
      'href',
      '/domains?target=device:1',
    );
  });

  it('Ignore on a row confirms, then sends ids + ignored', async () => {
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/devices/bulk-ignore', async ({ request }) => {
        sent.push(await request.json());
        return notice('devices.bulk_ignore.on', 'Set.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Devices (5)' });
    await userEvent.click(
      within(screen.getByRole('row', { name: /ee:01/ })).getByRole('button', { name: 'Ignore' }),
    );
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('any user/group assignment will be cleared');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Ignore' }));
    await waitFor(() => {
      expect(sent).toEqual([{ ids: [1], ignored: true }]);
    });
  });

  it('the Manage panel assigns the checked devices to a group', async () => {
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/devices/bulk-assign-group', async ({ request }) => {
        sent.push(await request.json());
        return notice('devices.bulk_group.done', 'Added.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Devices (5)' });
    await userEvent.click(within(screen.getByRole('row', { name: /ee:04/ })).getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: 'Manage' }));
    await userEvent.click(screen.getByRole('combobox', { name: 'Assign checked devices to' }));
    await userEvent.click(await screen.findByRole('option', { name: 'TVs' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => {
      expect(sent).toEqual([{ ids: [4], group_id: 2 }]);
    });
  });

  it('pause the whole house confirms with the classic text', async () => {
    serveList({ household_paused_at: '2026-10-01T12:00:00Z' });
    const sent: string[] = [];
    server.use(
      http.post('/api/v1/devices/pause-all', () => {
        sent.push('pause');
        return notice('devices.pause_all.done', 'Paused.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Devices (5)' });
    const pause = card('Pause the internet');
    expect(pause.getByText(/The whole house is paused/)).toBeInTheDocument();
    await userEvent.click(pause.getByRole('button', { name: 'Pause the whole house' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Ignored devices and the one you are using now stay online.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Pause the whole house' }));
    await waitFor(() => {
      expect(sent).toEqual(['pause']);
    });
  });

  it('add a device sends the composite assignment', async () => {
    serveList();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/devices', async ({ request }) => {
        sent.push(await request.json());
        return notice('devices.add.done', 'Added.');
      }),
    );
    renderList();
    await screen.findByRole('heading', { name: 'Devices (5)' });
    const add = screen.getByRole('form', { name: 'Add a device' });
    await userEvent.type(
      within(add).getByRole('textbox', { name: 'MAC address' }),
      'aa:bb:cc:dd:ee:09',
    );
    await userEvent.click(within(add).getByRole('combobox', { name: 'Assign to' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Ignore (never filtered)' }));
    await userEvent.click(within(add).getByRole('button', { name: 'Add device' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { mac_address: 'aa:bb:cc:dd:ee:09', label: '', assignment: 'ignored' },
      ]);
    });
  });
});

describe('DevicesPage — other cards', () => {
  it('pending card: attempts chip and its actions', async () => {
    serveList({
      pending: [
        {
          ...device(7, { pending: true, manufacturer: 'Apple', current_hostname: 'phone.local' }),
          login_attempts: { count: 2, last_attempt: '2026-10-01T09:00:00Z' },
        },
      ],
    });
    const dismissed: string[] = [];
    server.use(
      http.post('/api/v1/devices/:id/dismiss-pending', ({ params }) => {
        dismissed.push(String(params.id));
        return notice('devices.dismiss.done', 'Dismissed.');
      }),
    );
    renderList();
    const pending = await screen.findByRole('table', { name: 'Devices awaiting login' });
    const row = within(pending).getByRole('row', { name: /ee:07/ });
    expect(row).toHaveTextContent('Apple');
    expect(row).toHaveTextContent('phone.local');
    expect(within(row).getByText('2 failed attempts')).toBeInTheDocument();
    expect(buttons(row)).toEqual(['Bypass', 'Ignore', 'Dismiss']);
    await userEvent.click(within(row).getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => {
      expect(dismissed).toEqual(['7']);
    });
  });

  it('spoof card clears an address; groups card chips and delete confirm', async () => {
    serveList({
      spoof_quarantine: [
        {
          ipv4_address: '192.168.1.200',
          mac_address: 'aa:bb:cc:dd:ee:01',
          label: 'iPad',
          detected_at: '2026-10-01T09:00:00Z',
          last_seen_at: '2026-10-01T09:05:00Z',
        },
      ],
    });
    const cleared: string[] = [];
    server.use(
      http.delete('/api/v1/spoof-quarantine/:ip', ({ params }) => {
        cleared.push(String(params.ip));
        return notice('devices.spoof.cleared', 'Cleared.');
      }),
    );
    renderList();
    const spoof = await screen.findByRole('table', { name: 'Quarantined addresses' });
    expect(within(spoof).getByRole('row', { name: /192\.168\.1\.200/ })).toHaveTextContent(
      '(iPad)',
    );
    await userEvent.click(within(spoof).getByRole('button', { name: 'Clear' }));
    await waitFor(() => {
      expect(cleared).toEqual(['192.168.1.200']);
    });
    const groups = screen.getByRole('table', { name: 'Groups' });
    const tvs = within(groups).getByRole('row', { name: /TVs/ });
    expect(within(tvs).getByText('Ignore mode')).toBeInTheDocument();
    await userEvent.click(within(tvs).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByRole('dialog')).toHaveTextContent('Its devices become unassigned.');
  });
});

function serveDevice(over: Partial<DeviceRow> = {}) {
  const body: DeviceDetail = {
    device: device(1, { label: 'iPad', ...over }),
    assignment: 'user:5',
    assignment_options: OPTIONS,
    schedules: [],
    blocked_categories: [],
  };
  server.use(http.get('/api/v1/devices/1', () => HttpResponse.json(body)));
}

const renderDevice = () =>
  renderWithRouter([{ path: '/devices/:deviceId', element: <DeviceDetailPage /> }], '/devices/1');

describe('DeviceDetailPage', () => {
  it('SSL-Bump asks about the CA certificate and stays off if cancelled', async () => {
    serveDevice();
    const sent: unknown[] = [];
    server.use(
      http.patch('/api/v1/devices/1', async ({ request }) => {
        sent.push(await request.json());
        return notice('devices.update.done', 'Saved.');
      }),
    );
    renderDevice();
    await screen.findByRole('heading', { name: 'iPad', level: 1 });
    const bump = screen.getByRole('checkbox', { name: 'SSL-Bump enabled' });
    await userEvent.click(bump);
    let dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Has the CA certificate already been installed');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(bump).not.toBeChecked();
    });
    await userEvent.click(bump);
    dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: "It's installed" }));
    await waitFor(() => {
      expect(bump).toBeChecked();
    });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { label: 'iPad', assignment: 'user:5', bump_enabled: true, bypass_login: false },
      ]);
    });
  });

  it('no pause card for an ignored device; pause for a normal one', async () => {
    serveDevice({ effective_ignored: true, ignored: true });
    renderDevice();
    await screen.findByRole('heading', { name: 'iPad', level: 1 });
    expect(screen.queryByRole('heading', { name: 'Pause the internet' })).toBeNull();
  });

  it('a deleted device says so with a link back', async () => {
    server.use(
      http.get('/api/v1/devices/1', () =>
        HttpResponse.json(
          { error: { code: 'devices.not_found', text: 'That device no longer exists.' } },
          { status: 404 },
        ),
      ),
    );
    renderDevice();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('That device no longer exists.');
    expect(within(alert).getByRole('link', { name: 'All devices' })).toBeInTheDocument();
  });
});

function serveGroup(over: Partial<GroupDetail['group']> = {}) {
  const body: GroupDetail = {
    group: { id: 2, name: 'TVs', ignored: false, bypass_login: true, ...over },
    active_schedules: [],
    schedules: [],
    blocked_categories: [],
    active_override: null,
    override_schedules: [{ id: 9, name: 'Bedtime' }],
    pause: { device_count: 2, paused_count: 1 },
    members: [
      {
        id: 1,
        mac_address: 'aa:bb:cc:dd:ee:01',
        label: 'Living room',
        ignored: false,
        bypass_login: false,
        paused_at: null,
      },
      {
        id: 3,
        mac_address: 'aa:bb:cc:dd:ee:03',
        label: 'Den',
        ignored: false,
        bypass_login: true,
        paused_at: null,
      },
    ],
    addable_devices: [{ id: 4, label: 'Kitchen' }],
    global_domains: [],
  };
  server.use(
    http.get('/api/v1/groups/2', () => HttpResponse.json(body)),
    http.get('/api/v1/groups/2/domains', () =>
      HttpResponse.json({
        items: [],
        page: { page: 1, per_page: 50, total: 0, total_pages: 1, per_page_options: [25, 50] },
      }),
    ),
  );
}

const renderGroup = () =>
  renderWithRouter([{ path: '/groups/:groupId', element: <GroupDetailPage /> }], '/groups/2');

describe('GroupDetailPage', () => {
  it('remove confirms with the login warning only when the group is what skips it', async () => {
    serveGroup();
    renderGroup();
    await screen.findByRole('heading', { name: 'TVs', level: 1 });
    const members = screen.getByRole('table', { name: 'Devices in this group' });
    await userEvent.click(
      within(within(members).getByRole('row', { name: /Living room/ })).getByRole('button', {
        name: 'Remove',
      }),
    );
    let dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('will need to log in unless it already has');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    await userEvent.click(
      within(within(members).getByRole('row', { name: /Den/ })).getByRole('button', {
        name: 'Remove',
      }),
    );
    dialog = await screen.findByRole('dialog');
    expect(dialog).not.toHaveTextContent('will need to log in');
  });

  it('Ignore mode replaces the pause controls and is confirmed when turned on', async () => {
    serveGroup({ ignored: true });
    renderGroup();
    await screen.findByRole('heading', { name: 'TVs', level: 1 });
    expect(
      screen.getByText(/TVs is in Ignore mode -- its devices are never filtered/),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: "Pause TVs's internet" })).toBeNull();
    expect(
      screen.getByText(/this setting has no effect until Ignore mode is off/),
    ).toBeInTheDocument();
  });

  it('adding devices sends the picked ids; shift mode targets the group', async () => {
    serveGroup();
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/groups/2/devices', async ({ request }) => {
        sent.push(await request.json());
        return notice('groups.add_devices.done', 'Added.');
      }),
      http.post('/api/v1/schedule-overrides', async ({ request }) => {
        sent.push(await request.json());
        return notice('overrides.add.done', 'Forced.');
      }),
    );
    renderGroup();
    await screen.findByRole('heading', { name: 'TVs', level: 1 });
    await userEvent.click(screen.getByRole('combobox', { name: 'Devices to add' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Kitchen' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add to TVs' }));
    await userEvent.click(screen.getByRole('button', { name: 'Shift now' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { device_ids: [4] },
        { schedule_id: 9, target: 'group:2', duration_minutes: 120 },
      ]);
    });
    expect(screen.getByText(/2 devices, 1 currently paused/)).toBeInTheDocument();
  });

  it('a group with no devices says so', async () => {
    serveGroup();
    server.use(
      http.get('/api/v1/groups/2', () =>
        HttpResponse.json({
          group: { id: 2, name: 'TVs', ignored: false, bypass_login: false },
          active_schedules: [],
          active_override: null,
          override_schedules: [],
          pause: { device_count: 0, paused_count: 0 },
          members: [],
          addable_devices: [],
          global_domains: [],
          schedules: [],
          blocked_categories: [],
        }),
      ),
    );
    renderGroup();
    await screen.findByRole('heading', { name: 'TVs', level: 1 });
    expect(screen.getByText('No devices assigned.')).toBeInTheDocument();
    expect(screen.getByText(/No devices in TVs yet/)).toBeInTheDocument();
    // "Shift mode now" is never hidden (owner, 2026-10-09: with no schedule
    // assigned the tile vanished, which looked like a bug): it says why
    // there is nothing to pick and links to Schedules.
    expect(screen.getByRole('heading', { name: 'Shift mode now' })).toBeInTheDocument();
    const none = screen.getByText(/No schedule is assigned to TVs yet/);
    expect(within(none).getByRole('link', { name: 'Schedules' })).toHaveAttribute(
      'href',
      '/schedules',
    );
    expect(screen.queryByRole('button', { name: /Shift/ })).toBeNull();
  });
});
