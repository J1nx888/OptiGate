import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { DeviceDetail, DeviceRow, GroupDetail } from '@/api/endpoints/devices';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';
import { notPaused, pausedBy } from '@/pages/home/pauseFixtures';

import { DeviceDetailPage } from './DeviceDetailPage';
import { device, OPTIONS } from './deviceFixtures';
import { GroupDetailPage } from './GroupDetailPage';
import { peer } from './phoneFixtures';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const AVAS = { kind: 'user', id: 5, label: 'Ava' } as const;
const NOBODY = { kind: 'none', id: null, label: null } as const;
const TVS = { kind: 'group', id: 2, label: 'TVs' } as const;

const ALWAYS_ON = {
  id: 9,
  name: 'Bedtime',
  time_zone: 'America/New_York',
  lockout_all: true,
  is_fallback: false,
  is_global: false,
  category_count: 0,
  windows: [{ days: ['mon' as const], start_time: '21:00', end_time: '06:30' }],
  targets: { everyone: false, users: [{ id: 5, name: 'Ava' }], groups: [], devices: [] },
  on_now: true,
  until: null,
  shifted: false,
  device: null,
  on_devices: [],
  category_ids: [],
  via: [{ kind: 'person' as const, person_name: 'Ava' }],
};

/** Ava's iPad, and what is sent when it is changed. */
function serveDevice(over: Partial<DeviceRow> = {}, detail: Partial<DeviceDetail> = {}) {
  const row = device(1, { label: 'iPad', assignment: AVAS, ...over });
  const { kind, id } = row.assignment;
  const body: DeviceDetail = {
    device: row,
    on_now: [],
    assignment: id === null ? (kind === 'ignored' ? 'ignored' : '') : `${kind}:${String(id)}`,
    assignment_options: OPTIONS,
    schedules: [],
    blocked_categories: [],
    holiday: null,
    alerts: [],
    away: { enabled: false, peer: null, managed: null, app_ready: false },
    dns_pinning_checking: true,
    ...detail,
  };
  const sent: unknown[] = [];
  server.use(
    http.get('/api/v1/devices/1', () => HttpResponse.json(body)),
    http.patch('/api/v1/devices/1', async ({ request }) => {
      sent.push(await request.json());
      return notice('devices.update.done', 'Saved.');
    }),
  );
  return sent;
}

const renderDevice = async (name = 'iPad') => {
  renderWithRouter(
    [
      { path: '/devices/:deviceId', element: <DeviceDetailPage /> },
      { path: '/devices', element: <p>The list</p> },
    ],
    '/devices/1',
  );
  return screen.findByRole('heading', { name, level: 1 });
};

/** The row of a setting, its Change pressed. */
const change = async (title: string) => {
  const button = screen.getByRole('button', { name: `Change: ${title}` });
  await userEvent.click(button);
  const row = button.closest('li');
  if (!row) throw new Error('no row');
  return row;
};

const rowOf = (title: string) =>
  screen.getByRole('button', { name: `Change: ${title}` }).closest('li');

const answer = async (label: string) => {
  const dialog = await screen.findByRole('dialog');
  const question = dialog.textContent;
  await userEvent.click(within(dialog).getByRole('button', { name: label }));
  await waitFor(() => {
    expect(screen.queryByRole('dialog')).toBeNull();
  });
  return question;
};

describe("a device's page", () => {
  it('says whose it is, whether it is online and what is on, and pauses it', async () => {
    serveDevice({}, { on_now: [ALWAYS_ON], schedules: [ALWAYS_ON] });
    const paused: string[] = [];
    server.use(
      http.post('/api/v1/devices/1/pause', () => {
        paused.push('iPad');
        return notice('devices.pause.done', 'Paused.');
      }),
    );
    await renderDevice();

    expect(screen.getByText('Ava. Online.')).toBeInTheDocument();
    expect(screen.getByText('Internet off: Bedtime')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: "Open Ava's page" })).toHaveAttribute(
      'href',
      '/users/5?from=device:1',
    );
    const schedules = within(screen.getByRole('list', { name: 'Schedules' }));
    expect(schedules.getByText('For Ava.')).toBeInTheDocument();
    expect(schedules.getByRole('link', { name: 'Change Bedtime' })).toHaveAttribute(
      'href',
      '/schedules/9?from=device:1',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Pause iPad' }));
    await waitFor(() => {
      expect(paused).toEqual(['iPad']);
    });
  });

  it('changes the name and leaves the other settings as they are', async () => {
    const sent = serveDevice({ bypass_login: true });
    await renderDevice();
    const row = within(await change('Name'));
    const name = row.getByRole('textbox', { name: 'Name' });
    await userEvent.clear(name);
    await userEvent.type(name, "Ava's iPad");
    await userEvent.click(row.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ label: "Ava's iPad" }]);
    });
  });

  it.each([
    ['a waiting device gets online', { pending: true, assignment: NOBODY }, true],
    ["a child's device that still waits does too", { pending: true }, true],
    ['a signed-in device keeps its own setting', { pending: false }, false],
  ])('when it is said to belong to the whole house, %s', async (_what, over, online) => {
    const sent = serveDevice(over);
    await renderDevice();
    const row = within(await change('Whose it is'));
    await userEvent.click(row.getByRole('combobox', { name: 'Whose is it?' }));
    expect(screen.queryByRole('option', { name: "Don't filter it" })).toBeNull();
    await userEvent.click(await screen.findByRole('option', { name: 'The whole house' }));
    await userEvent.click(row.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ assignment: '', ...(online && { bypass_login: true }) }]);
    });
  });

  it('one that lost its owner says so until a parent says whose it is', async () => {
    const sent = serveDevice({ needs_owner: true, assignment: NOBODY });
    await renderDevice();
    expect(screen.getByText('No owner')).toBeInTheDocument();
    expect(screen.getByText(/^It no longer belongs to a child or group/)).toBeInTheDocument();

    const row = within(await change('Whose it is'));
    const picker = row.getByRole('combobox', { name: 'Whose is it?' });
    expect(picker).toHaveValue('');
    await userEvent.click(picker);
    await userEvent.click(await screen.findByRole('option', { name: 'The whole house' }));
    await userEvent.click(row.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ assignment: '' }]);
    });
  });

  it('a waiting device says it has no internet, and renaming it does not let it online', async () => {
    const sent = serveDevice({
      pending: true,
      assignment: NOBODY,
    });
    await renderDevice();
    expect(screen.getByText(/It has no internet until you say whose it is/)).toBeInTheDocument();
    expect(rowOf('Signing in')).toHaveTextContent('Waits for someone to sign in');
    expect(screen.queryByRole('button', { name: 'Pause iPad' })).toBeNull();
    const row = within(await change('Name'));
    await userEvent.click(row.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ label: 'iPad' }]);
    });
  });

  it('a waiting device that is paused can still be resumed', async () => {
    serveDevice({
      pending: true,
      pause: { by: 'device', since: '2026-12-01T12:00:00Z' },
      assignment: NOBODY,
    });
    await renderDevice();
    expect(screen.getByRole('button', { name: 'Resume iPad' })).toBeInTheDocument();
  });

  it.each([
    ['person', "Ava's internet is paused since"],
    ['house', 'The whole house is paused since'],
  ] as const)(
    'one held by the pause of the %s says so and has no Resume of its own',
    async (by, says) => {
      serveDevice({
        pause: { by, since: '2026-12-01T12:00:00Z' },
        assignment: { kind: 'user', id: 5, label: 'Ava' },
      });
      await renderDevice();
      expect(screen.getByText(new RegExp(`^${says}`))).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /^(Pause|Resume) iPad$/ })).toBeNull();
    },
  );

  it('shows the same owner to change as the row, after filtering is turned off and on again', async () => {
    const UNFILTERED = { kind: 'ignored', id: null, label: null } as const;
    // Each save brings the next of these.
    const serve = (now: Partial<DeviceRow>, ...next: Partial<DeviceRow>[]) => {
      serveDevice(now);
      const [after, ...rest] = next;
      if (!after) return;
      server.use(
        http.patch('/api/v1/devices/1', () => {
          serve(after, ...rest);
          return notice('devices.update.done', 'Saved.');
        }),
      );
    };
    serve({}, { assignment: UNFILTERED, ignored: true }, { assignment: NOBODY });
    await renderDevice();
    const whose = within(await change('Whose it is'));
    const picker = whose.getByRole('combobox', { name: 'Whose is it?' });
    expect(picker).toHaveValue('Ava');

    const filtering = within(await change('Filtering'));
    await userEvent.click(filtering.getByRole('button', { name: "Don't filter it" }));
    await answer("Don't filter it");
    await waitFor(() => {
      expect(picker).toHaveValue('');
    });
    expect(whose.getByRole('button', { name: 'Save' })).toBeDisabled();

    await userEvent.click(await filtering.findByRole('button', { name: 'Filter it again' }));
    await waitFor(() => {
      expect(picker).toHaveValue('The whole house');
    });
    expect(rowOf('Whose it is')).toHaveTextContent(
      "No one's, so only the rules for everyone apply",
    );
  });

  it('its protection away from home is off with that of the household', async () => {
    serveDevice({}, { away: { enabled: false, peer: peer(), managed: null, app_ready: false } });
    await renderDevice();
    expect(rowOf('Protection away from home')).toHaveTextContent(
      'Away from home is off for the household.',
    );
  });

  it('stops filtering only after asking', async () => {
    const sent = serveDevice();
    await renderDevice();
    const row = within(await change('Filtering'));
    await userEvent.click(row.getByRole('button', { name: "Don't filter it" }));
    expect(await answer('Cancel')).toContain("Don't filter iPad?");
    expect(sent).toEqual([]);
    await userEvent.click(row.getByRole('button', { name: "Don't filter it" }));
    await answer("Don't filter it");
    await waitFor(() => {
      expect(sent).toEqual([{ assignment: 'ignored' }]);
    });
  });

  it('one that is not filtered has no pause and only the settings that still count (internal #77, #214)', async () => {
    const sent = serveDevice({
      ignored: true,
      effective_ignored: true,
      assignment: { kind: 'ignored', id: null, label: null },
    });
    await renderDevice();
    expect(screen.getByText(/OptiGate doesn't filter it/)).toBeInTheDocument();
    expect(screen.getByText(/so none of this applies until it is/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause iPad' })).toBeNull();
    for (const setting of ['Signing in', 'Single pages and shows', 'Protection away from home']) {
      expect(screen.queryByRole('button', { name: `Change: ${setting}` })).toBeNull();
    }
    const row = within(await change('Filtering'));
    await userEvent.click(row.getByRole('button', { name: 'Filter it again' }));
    await waitFor(() => {
      expect(sent).toEqual([{ assignment: '' }]);
    });
  });

  it('one whose group is not filtered points to the group', async () => {
    serveDevice({ assignment: TVS, group_ignored: true, effective_ignored: true });
    await renderDevice();
    const row = within(await change('Filtering'));
    expect(row.getByText("Not filtered, because the group TVs isn't")).toBeInTheDocument();
    expect(row.getByRole('link', { name: 'the page of TVs' })).toHaveAttribute('href', '/groups/2');
  });

  it("asks about OptiGate's certificate before single pages are checked", async () => {
    const sent = serveDevice();
    await renderDevice();
    const row = within(await change('Single pages and shows'));
    const pages = row.getByRole('switch', { name: 'Check single pages and shows' });
    await userEvent.click(pages);
    expect(await answer('Cancel')).toContain("Is OptiGate's certificate already on this device?");
    expect(sent).toEqual([]);
    await userEvent.click(pages);
    await answer("It's installed");
    await waitFor(() => {
      expect(sent).toEqual([{ bump_enabled: true }]);
    });
  });

  it.each([
    [{}, 'Signs in as Ava'],
    [{ assignment: TVS }, 'Signed in'],
    [{ bypass_login: true }, 'Goes online without signing in'],
    [
      { assignment: TVS, group_bypass_login: true },
      'Goes online without signing in, because the group TVs does',
    ],
  ])('says how it signs in: %j', async (over: Partial<DeviceRow>, state) => {
    const sent = serveDevice(over);
    await renderDevice();
    const row = within(await change('Signing in'));
    expect(row.getByText(state)).toBeInTheDocument();
    await userEvent.click(row.getByRole('switch', { name: 'Go online without signing in' }));
    await waitFor(() => {
      expect(sent).toEqual([expect.objectContaining({ bypass_login: !over.bypass_login })]);
    });
  });

  it("refuses connections that skip OptiGate's DNS by its own switch, and says when its person's covers it", async () => {
    serveDevice({ user_dns_pin_enforce: true });
    let sent: unknown = null;
    server.use(
      http.put('/api/v1/devices/1/dns-pinning', async ({ request }) => {
        sent = await request.json();
        return notice('dns_pinning.enforce.on', 'x');
      }),
    );
    await renderDevice();
    const row = within(await change("Block apps that skip OptiGate's checks"));
    expect(row.getByText("On, for all of Ava's devices")).toBeInTheDocument();
    expect(row.getByText(/On for Ava, so this device is covered/)).toBeInTheDocument();
    await userEvent.click(row.getByRole('switch', { name: 'Refuse them' }));
    await waitFor(() => {
      expect(sent).toEqual({ enforce: true });
    });
  });

  it('says nothing is refused while checking is off', async () => {
    serveDevice({ dns_pin_enforce: true }, { dns_pinning_checking: false });
    await renderDevice();
    const row = within(await change("Block apps that skip OptiGate's checks"));
    expect(row.getByText('On, but the check itself is off')).toBeInTheDocument();
    expect(
      row.getByText(/Nothing is refused while DNS-pinned connection checking is off/),
    ).toBeInTheDocument();
  });

  it('lists where the device turned alerts on and removes one after asking', async () => {
    const alert = { created_at: '2026-10-24T20:00:00Z', last_sent_at: null };
    serveDevice(
      {},
      {
        alerts: [
          { id: 7, installed: true, ...alert },
          { id: 8, installed: false, ...alert },
        ],
      },
    );
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/devices/1/alerts/:id', ({ params }) => {
        removed.push(String(params.id));
        return notice('kids_alerts.removed', 'Alerts removed from this device.');
      }),
    );
    await renderDevice();
    const row = within(await change('Alerts on this device'));
    expect(row.getByText('On in 1 browser, On in 1 installed app')).toBeInTheDocument();
    const app = row.getByRole('row', { name: /Installed app/ });
    expect(app).toHaveTextContent('No alerts yet');
    await userEvent.click(within(app).getByRole('button', { name: 'Remove' }));
    await answer('Continue');
    await waitFor(() => {
      expect(removed).toEqual(['7']);
    });
  });

  it('has an alerts row only while alerts are on for the household or the device has some', async () => {
    serveDevice();
    await renderDevice();
    expect(screen.queryByText('Alerts on this device')).toBeNull();
  });

  it('while alerts are on, a device without any says how they are turned on', async () => {
    serveDevice();
    server.use(
      http.get('/api/v1/settings/kids-alerts', () =>
        HttpResponse.json({ enabled: true, text: 'title', people: [] }),
      ),
    );
    await renderDevice();
    await screen.findByText('Alerts on this device');
    const row = within(await change('Alerts on this device'));
    expect(row.getByText(/This device hasn't turned alerts on/)).toBeInTheDocument();
  });

  it('keeps its addresses folded, with who made it and what it calls itself', async () => {
    serveDevice({
      manufacturer: 'Apple',
      current_hostname: 'ava-ipad',
      current_ip: '192.168.1.200',
    });
    await renderDevice();
    await userEvent.click(screen.getByRole('button', { name: 'Network details' }));
    const table = within(screen.getByRole('table', { name: 'Device details' }));
    expect(table.getByRole('row', { name: 'Made by Apple' })).toBeInTheDocument();
    expect(table.getByRole('row', { name: 'Network name ava-ipad' })).toBeInTheDocument();
    expect(table.getByRole('row', { name: 'Current IP 192.168.1.200' })).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Open the sites for this device alone' }),
    ).toHaveAttribute('href', '/rules?tab=sites&target=device:1');
  });

  it.each([
    ['its last row', 'button'],
    ['the menu beside its name', 'menuitem'],
  ])('is deleted from %s after asking, and goes back to the list', async (_where, role) => {
    serveDevice();
    const deleted: string[] = [];
    server.use(
      http.delete('/api/v1/devices/:id', ({ params }) => {
        deleted.push(String(params.id));
        return notice('devices.delete.done', 'Device removed.');
      }),
    );
    await renderDevice();
    if (role === 'menuitem') {
      await userEvent.click(screen.getByRole('button', { name: 'More for iPad' }));
    }
    await userEvent.click(screen.getByRole(role, { name: 'Delete this device' }));
    expect(await answer('Delete')).toContain('Delete iPad?');
    expect(await screen.findByText('The list')).toBeInTheDocument();
    expect(deleted).toEqual(['1']);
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
    renderWithRouter([{ path: '/devices/:deviceId', element: <DeviceDetailPage /> }], '/devices/1');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('That device no longer exists.');
    expect(within(alert).getByRole('link', { name: 'All devices' })).toBeInTheDocument();
  });
});

function serveGroup(over: Partial<GroupDetail['group']> = {}, detail: Partial<GroupDetail> = {}) {
  const inGroup = { assignment: TVS, group_bypass_login: true };
  const body: GroupDetail = {
    group: { id: 2, name: 'TVs', ignored: false, bypass_login: true, ...over },
    on_now: [],
    schedules: [],
    blocked_categories: [],
    holiday: null,
    active_override: null,
    override_schedules: [{ id: 9, name: 'Bedtime' }],
    pause: notPaused(2, 1),
    members: [
      device(1, { label: 'Living room', ...inGroup }),
      device(3, { label: 'Den', online: false, bypass_login: true, ...inGroup }),
    ],
    addable_devices: [{ id: 4, label: 'Kitchen' }],
    ...detail,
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

const renderGroup = async () => {
  renderWithRouter(
    [
      { path: '/groups/:groupId', element: <GroupDetailPage /> },
      { path: '/devices', element: <p>The list</p> },
    ],
    '/groups/2',
  );
  await screen.findByRole('heading', { name: 'TVs', level: 1 });
};

describe("a group's page", () => {
  it('says how many devices are online or paused, and pauses the rest or resumes', async () => {
    serveGroup();
    const asked: string[] = [];
    server.use(
      http.post('/api/v1/groups/2/:action', ({ params }) => {
        asked.push(String(params.action));
        return notice('groups.pause.done', 'Done.');
      }),
    );
    await renderGroup();
    expect(screen.getByText('2 devices. 1 online.')).toBeInTheDocument();
    expect(screen.getByText('1 of 2 devices is paused')).toBeInTheDocument();
    expect(screen.getByText('No schedule on right now')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Pause TVs' }));
    await answer('Pause');
    await userEvent.click(screen.getByRole('button', { name: 'Resume TVs' }));
    await waitFor(() => {
      expect(asked).toEqual(['pause', 'resume']);
    });
  });

  it('a paused group says since when, or that the whole house is paused', async () => {
    serveGroup({}, { pause: pausedBy('device', 2) });
    await renderGroup();
    expect(screen.getByText(/^Internet paused since/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause TVs' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Resume TVs' })).toBeInTheDocument();
  });

  it('a group held by the pause of the whole house points to its Resume', async () => {
    serveGroup({}, { pause: pausedBy('house', 2) });
    await renderGroup();
    expect(screen.getByRole('link', { name: 'Resume it on Devices' })).toHaveAttribute(
      'href',
      '/devices',
    );
    expect(screen.queryByRole('button', { name: 'Resume TVs' })).toBeNull();
  });

  it('removing a device warns about the sign-in only when the group is what skips it', async () => {
    serveGroup();
    await renderGroup();
    await userEvent.click(screen.getByRole('button', { name: 'Remove Living room' }));
    expect(await answer('Cancel')).toContain('it has to sign in unless it already did');
    await userEvent.click(screen.getByRole('button', { name: 'Remove Den' }));
    expect(await answer('Cancel')).not.toContain('sign in');
    expect(screen.getByRole('link', { name: 'Open Den' })).toHaveAttribute(
      'href',
      '/devices/3?from=group:2',
    );
  });

  it('adds the picked devices, and puts another schedule on for the group', async () => {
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
    await renderGroup();
    await userEvent.click(screen.getByRole('button', { name: 'Add devices' }));
    await userEvent.click(screen.getByRole('combobox', { name: 'Devices to add' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Kitchen' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add to TVs' }));
    await userEvent.click(screen.getByRole('button', { name: 'Use another schedule' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Use it now' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { device_ids: [4] },
        { schedule_id: 9, target: 'group:2', duration_minutes: 120 },
      ]);
    });
  });

  it('changes its settings, asking before it stops filtering', async () => {
    serveGroup();
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/groups/2/:setting', async ({ params, request }) => {
        sent.push([params.setting, await request.json()]);
        return notice('groups.ignored.on', 'Done.');
      }),
    );
    await renderGroup();
    const signing = within(await change('Signing in'));
    expect(signing.getByText('They go online without signing in')).toBeInTheDocument();
    await userEvent.click(signing.getByRole('switch', { name: 'Go online without signing in' }));
    const filtering = within(await change('Filtering'));
    await userEvent.click(filtering.getByRole('button', { name: "Don't filter them" }));
    expect(await answer("Don't filter them")).toContain("Don't filter the devices in TVs?");
    await waitFor(() => {
      expect(sent).toEqual([
        ['bypass-login', { enabled: false }],
        ['ignored', { enabled: true }],
      ]);
    });
  });

  it('one that is not filtered has no pause and no other schedule to use', async () => {
    serveGroup({ ignored: true });
    await renderGroup();
    expect(screen.getByText('Not filtered', { selector: '.MuiChip-label' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause TVs' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Use another schedule' })).toBeNull();
    const signing = within(await change('Signing in'));
    expect(signing.getByText(/does nothing while the group isn't filtered/)).toBeInTheDocument();
    const filtering = within(await change('Filtering'));
    expect(filtering.getByRole('button', { name: 'Filter them again' })).toBeInTheDocument();
  });

  it('an empty group says so, and why there is no schedule to use', async () => {
    serveGroup({}, { pause: notPaused(0), members: [], override_schedules: [] });
    await renderGroup();
    expect(screen.getByText('No devices yet.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause TVs' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Use another schedule' }));
    const none = await screen.findByText(/There is no schedule for TVs to use yet/);
    expect(within(none).getByRole('link', { name: 'Schedules' })).toHaveAttribute(
      'href',
      '/rules?tab=schedules',
    );
  });

  it.each([
    ['its last row', 'button'],
    ['the menu beside its name', 'menuitem'],
  ])('is deleted from %s after asking, and goes back to the list', async (_where, role) => {
    serveGroup();
    const deleted: string[] = [];
    server.use(
      http.delete('/api/v1/groups/:id', ({ params }) => {
        deleted.push(String(params.id));
        return notice('groups.delete.done', 'Deleted.');
      }),
    );
    await renderGroup();
    if (role === 'menuitem') {
      await userEvent.click(screen.getByRole('button', { name: 'More for TVs' }));
    }
    await userEvent.click(screen.getByRole(role, { name: 'Delete this group' }));
    expect(await answer('Delete')).toContain('Delete TVs? The devices stay, and belong to no one.');
    expect(await screen.findByText('The list')).toBeInTheDocument();
    expect(deleted).toEqual(['2']);
  });
});
