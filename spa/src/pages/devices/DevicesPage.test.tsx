import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type {
  DeviceRow,
  DevicesResponse,
  ListedGroup,
  PendingDevice,
} from '@/api/endpoints/devices';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';
import { notPaused, pausedBy } from '@/pages/home/pauseFixtures';

import { device, OPTIONS } from './deviceFixtures';
import { DevicesPage } from './DevicesPage';

const AVA = { kind: 'user', id: 5, label: 'Ava' } as const;
const TVS = { kind: 'group', id: 2, label: 'TVs' } as const;

const group = (over: Partial<ListedGroup> = {}): ListedGroup => ({
  id: 2,
  name: 'TVs',
  ignored: false,
  bypass_login: true,
  device_count: 3,
  site_count: 12,
  pause: notPaused(3),
  ...over,
});

const waiting = (id: number, over: Partial<PendingDevice> = {}): PendingDevice => ({
  ...device(id, { pending: true, manufacturer: 'Samsung' }),
  login_attempts: null,
  ...over,
});

/** Answers the list and collects what it was asked for. `itemsOf`: whose
 *  devices, where the test asks for more than one list. */
function serveList(
  over: Partial<DevicesResponse> = {},
  itemsOf?: (owner: string | null) => DeviceRow[],
) {
  const asked: Record<string, string>[] = [];
  const body: DevicesResponse = {
    items: [],
    page: { page: 1, per_page: 50, total: 1, total_pages: 1, per_page_options: [25, 50] },
    pending: [],
    without_owner: [],
    spoof_quarantine: [],
    groups: [group()],
    household_paused_at: null,
    any_devices_exist: true,
    assignment_options: OPTIONS,
    ...over,
  };
  server.use(
    http.get('/api/v1/devices', ({ request }) => {
      const { searchParams } = new URL(request.url);
      asked.push(Object.fromEntries(searchParams));
      return HttpResponse.json({
        ...body,
        items: itemsOf?.(searchParams.get('owner')) ?? body.items,
      });
    }),
  );
  return asked;
}

/** Collects what is sent to `path`: whose it is in the address, else the body. */
function record(method: 'post' | 'patch' | 'delete', path: string) {
  const sent: unknown[] = [];
  server.use(
    http[method](`/api/v1${path}`, async ({ request, params }) => {
      sent.push(Object.keys(params).length > 0 ? { ...params } : await request.json());
      return HttpResponse.json({
        notice: { code: 'x', text: 'Done.', params: {}, level: 'success' },
      });
    }),
  );
  return sent;
}

const open = (address = '/devices') =>
  renderWithRouter([{ path: '/devices', element: <DevicesPage /> }], address);

async function row(list: string, name: string) {
  const root = within(await screen.findByRole('list', { name: list }))
    .getByText(name)
    .closest('li');
  if (!root) throw new Error('no row');
  return root;
}

const buttons = (root: HTMLElement) =>
  within(root)
    .queryAllByRole('button')
    .map((button) => button.textContent);

/** Answers the question that opened, and gives what it asked. */
const answer = async (label: string) => {
  const dialog = await screen.findByRole('dialog');
  const question = dialog.textContent;
  await userEvent.click(within(dialog).getByRole('button', { name: label }));
  return question;
};

describe('DevicesPage: all devices', () => {
  const ITEMS: DeviceRow[] = [
    device(1, { label: "Ava's phone", assignment: AVA, has_app: true }),
    device(2, { label: "Ben's tablet", pause: { by: 'device', since: '2026-10-01T11:00:00Z' } }),
    device(3, {
      label: 'Living room TV',
      assignment: TVS,
      group_ignored: true,
      effective_ignored: true,
    }),
    device(4, { manufacturer: 'Acme', online: false }),
    device(5, {
      label: 'Old laptop',
      pending: true,
      online: false,
      last_seen_at: '2026-10-01T10:00:00Z',
    }),
  ];

  it('says whose each device is, whether it is online, and only what is out of the ordinary', async () => {
    serveList({ items: ITEMS });
    open();

    const phone = await row('Devices', "Ava's phone");
    expect(phone).toHaveTextContent("Ava's phoneAva. Phone with the OptiGate app. Online.");
    expect(within(phone).getByRole('link', { name: "Open Ava's phone" })).toHaveAttribute(
      'href',
      '/devices/1',
    );
    expect(await row('Devices', "Ben's tablet")).toHaveTextContent(
      "Ben's tabletPausedNo one's. Online.",
    );
    expect(await row('Devices', 'Living room TV')).toHaveTextContent('Not filteredTVs. Online.');
    // Nobody named it, so its address tells it from another of its maker.
    expect(await row('Devices', 'Unnamed device, made by Acme')).toHaveTextContent(
      "No one's. aa:bb:cc:dd:ee:04. Never seen.",
    );
    expect(await row('Devices', 'Old laptop')).toHaveTextContent(
      /No internet yetNo one's\. Last seen Oct 1, /,
    );
  });

  it('names the devices without an owner first, to give to someone or resume', async () => {
    const updated: unknown[] = [];
    server.use(
      http.patch('/api/v1/devices/:id', async ({ request, params }) => {
        updated.push([params.id, await request.json()]);
        return HttpResponse.json({
          notice: { code: 'x', text: 'Saved.', params: {}, level: 'success' },
        });
      }),
    );
    const resumed = record('post', '/devices/:id/resume');
    serveList({
      without_owner: [
        device(1, {
          label: "Ben's tablet",
          needs_owner: true,
          pause: { by: 'device', since: '2026-12-01T12:00:00Z' },
        }),
        device(2, { label: 'Laptop', needs_owner: true }),
      ],
    });
    open();

    const tablet = await row('No owner', "Ben's tablet");
    expect(tablet).toHaveTextContent('is still paused.');
    const laptop = await row('No owner', 'Laptop');
    expect(laptop).toHaveTextContent('so only the rules for everyone apply.');
    expect(buttons(laptop)).not.toContain('Resume');

    await userEvent.click(within(tablet).getByRole('button', { name: "Resume Ben's tablet" }));
    const save = within(laptop).getByRole('button', { name: 'Save whose Laptop is' });
    expect(save).toBeDisabled();
    await userEvent.click(within(laptop).getByRole('combobox', { name: 'Whose is it?' }));
    await userEvent.click(await screen.findByRole('option', { name: 'Ava' }));
    await userEvent.click(save);

    await waitFor(() => {
      expect(updated).toEqual([['2', { assignment: 'user:5' }]]);
      expect(resumed).toEqual([{ id: '1' }]);
    });
  });

  it('calls out a device that lost its owner, also while it is paused', async () => {
    serveList({
      items: [
        device(1, { label: 'Tablet', needs_owner: true }),
        device(2, {
          label: 'Phone',
          needs_owner: true,
          pause: { by: 'device', since: '2026-12-01T12:00:00Z' },
        }),
        device(3, { label: 'Lamp' }),
      ],
    });
    open();

    expect(await row('Devices', 'Tablet')).toHaveTextContent("TabletNo ownerNo one's. Online.");
    expect(await row('Devices', 'Phone')).toHaveTextContent("PhonePausedNo ownerNo one's. Online.");
    expect(await row('Devices', 'Lamp')).toHaveTextContent("LampNo one's. Online.");
  });

  it('offers Pause, Resume while paused, and neither for a device that is not filtered (internal #77)', async () => {
    serveList({ items: ITEMS });
    const paused = record('post', '/devices/:id/pause');
    const resumed = record('post', '/devices/:id/resume');
    open();

    const phone = await row('Devices', "Ava's phone");
    expect(buttons(phone)).toEqual(['Pause the internet']);
    expect(buttons(await row('Devices', 'Living room TV'))).toEqual([]);
    await userEvent.click(
      within(phone).getByRole('button', { name: "Pause the internet on Ava's phone" }),
    );
    await userEvent.click(screen.getByRole('button', { name: "Resume Ben's tablet" }));

    await waitFor(() => {
      expect([paused, resumed]).toEqual([[{ id: '1' }], [{ id: '2' }]]);
    });
  });

  it('shows one person, the groups or no one, and searches, all kept in the address', async () => {
    const asked = serveList({ items: ITEMS });
    open('/devices?tab=devices');

    await userEvent.click(await screen.findByRole('button', { name: 'Ava' }));
    await waitFor(() => {
      expect(asked.at(-1)).toEqual({ owner: 'user:5', page: '1' });
    });
    await userEvent.type(await screen.findByRole('searchbox'), 'samsung');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => {
      expect(asked.at(-1)).toEqual({ owner: 'user:5', q: 'samsung', page: '1' });
    });
    await userEvent.click(await screen.findByRole('button', { name: "No one's" }));
    await waitFor(() => {
      expect(asked.at(-1)).toEqual({ owner: 'none', q: 'samsung', page: '1' });
    });
  });

  it('says when nothing matches', async () => {
    serveList();
    open();
    expect(await screen.findByText('No device matches.')).toBeInTheDocument();
  });

  it('shows ticks and what can be done to several only when asked', async () => {
    serveList({ items: ITEMS });
    const ignored = record('post', '/devices/bulk-ignore');
    open();

    await row('Devices', "Ava's phone");
    expect(screen.queryByRole('checkbox')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Select several' }));
    const tools = screen.getByRole('toolbar');
    expect(within(tools).getByRole('button', { name: 'Delete' })).toBeDisabled();

    await userEvent.click(screen.getByRole('checkbox', { name: "Select Ava's phone" }));
    await userEvent.click(screen.getByRole('checkbox', { name: "Select Ben's tablet" }));
    expect(tools).toHaveTextContent('2 devices selected.');
    await userEvent.click(within(tools).getByRole('button', { name: "Don't filter" }));
    expect(await answer("Don't filter")).toContain('they no longer belong to a child or group');

    await waitFor(() => {
      expect(ignored).toEqual([{ ids: [1, 2], ignored: true }]);
    });
    expect(await within(tools).findByText('0 devices selected.')).toBeInTheDocument();
  });

  it('leaves out what was ticked in another list after Back, and what the page no longer has', async () => {
    const avas = [
      device(1, { label: "Ava's phone", assignment: AVA }),
      device(6, { label: "Ava's tablet", assignment: AVA }),
    ];
    const bens = device(2, { label: "Ben's tablet" });
    let everyones = [...avas, bens];
    serveList({}, (owner) => (owner === 'user:5' ? avas : everyones));
    const deleted = record('post', '/devices/bulk-delete');
    const { router, queryClient } = open();
    const shows = async (count: number) => {
      await waitFor(() => {
        expect(screen.getByRole('list', { name: 'Devices' }).children).toHaveLength(count);
      });
    };

    await userEvent.click(await screen.findByRole('button', { name: 'Ava' }));
    await shows(2);
    await userEvent.click(screen.getByRole('button', { name: 'Select several' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all on this page' }));
    const tools = screen.getByRole('toolbar');
    expect(tools).toHaveTextContent('2 devices selected.');

    await act(() => router.navigate(-1));
    await shows(3);
    expect(tools).toHaveTextContent('0 devices selected.');
    await userEvent.click(screen.getByRole('checkbox', { name: "Select Ben's tablet" }));
    await userEvent.click(screen.getByRole('checkbox', { name: "Select Ava's phone" }));

    everyones = [bens];
    await act(() => queryClient.invalidateQueries());
    await shows(1);
    expect(tools).toHaveTextContent('1 device selected.');
    await userEvent.click(within(tools).getByRole('button', { name: 'Delete' }));
    await answer('Delete');
    await waitFor(() => {
      expect(deleted).toEqual([{ ids: [2] }]);
    });
  });

  it('shows the search of the address again after Back', async () => {
    serveList({ items: ITEMS });
    const { router } = open('/devices?q=samsung');
    const box = await screen.findByRole('searchbox');

    await userEvent.clear(box);
    await userEvent.type(box, 'acme{Enter}');
    expect(router.state.location.search).toContain('q=acme');
    await act(() => router.navigate(-1));

    expect(box).toHaveValue('samsung');
  });

  it.each([
    ['Pause', '/devices/bulk-pause'],
    ['Resume', '/devices/bulk-resume'],
    ['Filter again', '/devices/bulk-ignore'],
    ['Delete', '/devices/bulk-delete'],
  ])('%s goes to every ticked device', async (label, path) => {
    serveList({ items: ITEMS });
    const sent = record('post', path);
    open();

    await userEvent.click(await screen.findByRole('button', { name: 'Select several' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all on this page' }));
    await userEvent.click(within(screen.getByRole('toolbar')).getByRole('button', { name: label }));
    if (label === 'Delete') await answer('Delete');

    await waitFor(() => {
      expect(sent).toEqual([expect.objectContaining({ ids: [1, 2, 3, 4, 5] })]);
    });
  });

  it('puts the ticked devices in a group', async () => {
    serveList({ items: ITEMS });
    const sent = record('post', '/devices/bulk-assign-group');
    open();

    await userEvent.click(await screen.findByRole('button', { name: 'Select several' }));
    await userEvent.click(screen.getByRole('checkbox', { name: "Select Ben's tablet" }));
    await userEvent.click(screen.getByRole('button', { name: 'Put in a group' }));
    await userEvent.click(await screen.findByRole('combobox', { name: 'Group' }));
    await userEvent.click(await screen.findByRole('option', { name: 'TVs' }));
    await userEvent.click(screen.getByRole('button', { name: 'Put in the group' }));

    await waitFor(() => {
      expect(sent).toEqual([{ ids: [2], group_id: 2 }]);
    });
  });
});

describe('DevicesPage: above the tabs', () => {
  it('pauses the whole house after asking', async () => {
    serveList();
    const sent = record('post', '/devices/pause-all');
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Pause the whole house' }));
    expect(await answer('Pause the whole house')).toContain(
      "Devices that aren't filtered and the one you are using now stay online.",
    );
    await waitFor(() => {
      expect(sent).toHaveLength(1);
    });
  });

  it('says the house is paused, with Resume in place of Pause', async () => {
    serveList({ household_paused_at: '2026-10-01T12:00:00Z' });
    const sent = record('post', '/devices/resume-all');
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Resume everyone' }));
    expect(screen.queryByRole('button', { name: 'Pause the whole house' })).toBeNull();
    await waitFor(() => {
      expect(sent).toHaveLength(1);
    });
  });

  it('adds a device by its MAC address and closes', async () => {
    serveList();
    const sent = record('post', '/devices');
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a device' }));
    const form = await screen.findByRole('form', { name: 'Add a device' });
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'MAC address' }),
      'aa:bb:cc:dd:ee:09',
    );
    await userEvent.click(within(form).getByRole('combobox', { name: 'Whose is it?' }));
    await userEvent.click(await screen.findByRole('option', { name: 'TVs (group)' }));
    await userEvent.click(within(form).getByRole('button', { name: 'Add device' }));
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a device' })).toBeNull();
    });
    expect(sent).toEqual([{ mac_address: 'aa:bb:cc:dd:ee:09', label: '', assignment: 'group:2' }]);
  });

  it('warns first about a copied MAC address, and clears one', async () => {
    serveList({
      pending: [waiting(7)],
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
    const cleared = record('delete', '/spoof-quarantine/:ip');
    open();
    const spoof = await screen.findByRole('table', { name: 'Quarantined addresses' });
    const headings = screen.getAllByRole('heading', { level: 2 }).map((each) => each.textContent);
    expect(headings.slice(0, 2)).toEqual(['Devices posing as others (1)', 'New on the network']);
    await userEvent.click(within(spoof).getByRole('button', { name: 'Clear' }));
    await waitFor(() => {
      expect(cleared).toEqual([{ ip: '192.168.1.200' }]);
    });
  });
});

describe('DevicesPage: new on the network', () => {
  const NAME = 'Unnamed device, made by Samsung';

  async function choose(whose: string) {
    const device = within(await row('New on the network', NAME));
    expect(device.getByRole('button', { name: /^Save/ })).toBeDisabled();
    await userEvent.click(device.getByRole('combobox', { name: 'Whose is it?' }));
    await userEvent.click(await screen.findByRole('option', { name: whose }));
    return () => userEvent.click(device.getByRole('button', { name: /^Save/ }));
  }

  it('says when it was first seen, that it has no internet, and any refused sign-in', async () => {
    serveList({
      pending: [
        waiting(7),
        waiting(8, {
          current_hostname: 'phone.local',
          login_attempts: { count: 3, last_attempt: '2026-10-01T19:05:00Z' },
        }),
      ],
    });
    open();
    const first = await row('New on the network', NAME);
    expect(first).toHaveTextContent(/First seen Oct 1, .*\. It has no internet until you choose\./);
    expect(first).not.toHaveTextContent('tried to sign in');
    expect(within(first).getByRole('link', { name: NAME })).toHaveAttribute('href', '/devices/7');
    expect(await row('New on the network', 'phone.local')).toHaveTextContent(
      /Someone tried to sign in 3 times, last Oct 1, /,
    );
  });

  it('gives it to a child and leaves its other settings as they are', async () => {
    serveList({ pending: [waiting(7)] });
    const sent = record('patch', '/devices/7');
    open();
    const save = await choose('Ava');
    await save();
    await waitFor(() => {
      expect(sent).toEqual([{ assignment: 'user:5' }]);
    });
  });

  it('the whole house: says what that means and lets it online as no one’s', async () => {
    serveList({ pending: [waiting(7)] });
    const sent = record('post', '/devices/:id/bypass-login');
    open();
    const save = await choose('The whole house');
    expect(screen.getByRole('status')).toHaveTextContent(
      'It belongs to no one, so only the rules for everyone apply.',
    );
    await save();
    await waitFor(() => {
      expect(sent).toEqual([{ id: '7' }]);
    });
  });

  it("asks before it isn't filtered", async () => {
    serveList({ pending: [waiting(7)] });
    const sent = record('post', '/devices/bulk-ignore');
    open();
    const save = await choose("Don't filter it");
    await save();
    await answer("Don't filter it");
    await waitFor(() => {
      expect(sent).toEqual([{ ids: [7], ignored: true }]);
    });
  });

  it('Not now hides it', async () => {
    serveList({ pending: [waiting(7)] });
    const sent = record('post', '/devices/:id/dismiss-pending');
    open();
    await userEvent.click(await screen.findByRole('button', { name: `Not now: ${NAME}` }));
    await waitFor(() => {
      expect(sent).toEqual([{ id: '7' }]);
    });
  });
});

describe('DevicesPage: groups', () => {
  const groups = [
    group(),
    group({ id: 3, name: 'Smart home', ignored: true, device_count: 8, site_count: 0 }),
    group({
      id: 4,
      name: 'Consoles',
      bypass_login: false,
      device_count: 1,
      site_count: 1,
      pause: pausedBy('device'),
    }),
    group({
      id: 5,
      name: 'Spare',
      bypass_login: false,
      device_count: 0,
      site_count: 0,
      pause: notPaused(0),
    }),
  ];

  it('says what each group is, and offers Pause where it has an effect', async () => {
    serveList({ groups });
    open('/devices?tab=groups');
    const tvs = await row('Groups', 'TVs');
    expect(tvs).toHaveTextContent(
      '3 devices. Go online without signing in. 12 sites of their own.',
    );
    expect(buttons(tvs)).toEqual(['Pause']);
    const home = await row('Groups', 'Smart home');
    expect(home).toHaveTextContent('Not filtered8 devices.');
    expect(buttons(home)).toEqual([]);
    const consoles = await row('Groups', 'Consoles');
    expect(consoles).toHaveTextContent('Paused1 device. 1 site of their own.');
    expect(buttons(consoles)).toEqual(['Resume']);
    expect(buttons(await row('Groups', 'Spare'))).toEqual([]);
  });

  it('says when only some of a group are paused, and offers both', async () => {
    serveList({ groups: [group({ pause: notPaused(3, 1) })] });
    open('/devices?tab=groups');
    const tvs = await row('Groups', 'TVs');
    expect(tvs).toHaveTextContent('1 is paused.');
    expect(buttons(tvs)).toEqual(['Pause', 'Resume']);
  });

  it('one held by the pause of the whole house says so and has no Resume of its own', async () => {
    serveList({ groups: [group({ pause: pausedBy('house', 3) })] });
    open('/devices?tab=groups');
    const tvs = await row('Groups', 'TVs');
    expect(tvs).toHaveTextContent('Whole house paused');
    expect(buttons(tvs)).toEqual([]);
  });

  it('pauses a group after asking, and adds one', async () => {
    serveList({ groups });
    const paused = record('post', '/groups/:id/pause');
    const added = record('post', '/groups');
    open('/devices?tab=groups');
    await userEvent.click(await screen.findByRole('button', { name: 'Pause TVs' }));
    expect(await answer('Pause')).toContain('every device in TVs');
    await waitFor(() => {
      expect(paused).toEqual([{ id: '2' }]);
    });
    await userEvent.click(await screen.findByRole('button', { name: 'Add a group' }));
    const form = await screen.findByRole('form', { name: 'Add a group' });
    await userEvent.type(within(form).getByRole('textbox', { name: 'Group name' }), 'Printers');
    await userEvent.click(within(form).getByRole('button', { name: 'Add a group' }));
    await waitFor(() => {
      expect(added).toEqual([{ name: 'Printers' }]);
    });
  });
});
