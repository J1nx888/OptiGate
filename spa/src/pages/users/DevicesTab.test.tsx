import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { DeviceAssignment } from '@/api/endpoints/devices';
import type { ChildDevice } from '@/api/endpoints/users';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { childDevice, detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

function show(devices: ChildDevice[] = []) {
  serveChild(detail({ devices }));
  renderPage(<UserDetailPage />, { path: '/users/1?tab=devices', pattern: '/users/:userId' });
}

/** Two known devices, the second as `assignment` says; returns what is saved. */
function serveKnown(assignment: DeviceAssignment) {
  const saved: unknown[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () =>
      HttpResponse.json({
        users: [],
        groups: [],
        devices: [
          { id: 7, label: 'iPad', mac_address: 'aa:bb:cc:dd:ee:01' },
          { id: 12, label: 'Laptop', mac_address: 'aa:bb:cc:dd:ee:12' },
        ],
      }),
    ),
    http.get('/api/v1/devices/12', () =>
      HttpResponse.json({
        device: { id: 12, label: 'Laptop', assignment, bump_enabled: true, bypass_login: false },
      }),
    ),
    http.patch('/api/v1/devices/12', async ({ request }) => {
      saved.push(await request.json());
      return notice('devices.update.done', 'Saved.');
    }),
  );
  return saved;
}

const pickLaptop = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Add a device' }));
  await userEvent.click(await screen.findByRole('combobox', { name: 'Device' }));
  await userEvent.click(await screen.findByRole('option', { name: 'Laptop' }));
};

const PAUSED = { by: 'device', since: '2026-01-12T17:00:00Z' } as const;

describe('Devices on a child page', () => {
  it('says how each device is, and opens its page', async () => {
    show([
      childDevice({ label: 'Phone', online: true, has_app: true, battery_percent: 71 }),
      childDevice({ id: 8, label: 'Old phone', has_app: true, pause: PAUSED }),
      childDevice({ id: 9, label: null, ignored: true, last_seen_at: '2026-01-12T17:00:00Z' }),
    ]);

    const rows = within(await screen.findByRole('list', { name: "Alex's devices" }));
    const [phone, old, unnamed] = rows.getAllByRole('listitem');
    expect(phone).toHaveTextContent('PhoneOnlineHas the OptiGate app, battery 71%');
    expect(old).toHaveTextContent('Old phonePausedHas the OptiGate app. Never seen');
    expect(unnamed).toHaveTextContent('aa:bb:cc:dd:ee:01Not filteredLast seen Jan 12, 12:00 PM');
    expect(rows.getByRole('link', { name: 'Open Phone' })).toHaveAttribute(
      'href',
      '/devices/7?from=user:1',
    );
  });

  it('pauses and resumes a device without opening it', async () => {
    const sent: string[] = [];
    server.use(
      http.post('/api/v1/devices/:id/:action', ({ params }) => {
        sent.push(`${String(params.action)} ${String(params.id)}`);
        return notice('devices.pause.done', 'Done.');
      }),
    );
    show([
      childDevice({ label: 'iPad' }),
      childDevice({ id: 8, label: 'Laptop', pause: PAUSED }),
      childDevice({ id: 9, label: 'Phone', has_app: true }),
    ]);

    await userEvent.click(await screen.findByRole('button', { name: 'Pause iPad' }));
    await userEvent.click(screen.getByRole('button', { name: 'Resume Laptop' }));
    // The app has a pause of its own, so this one says which it is.
    await userEvent.click(screen.getByRole('button', { name: 'Pause the internet on Phone' }));

    await waitFor(() => {
      expect(sent).toEqual(['pause 7', 'resume 8', 'pause 9']);
    });
  });

  it.each([
    ['the pause of the child', { pause: { ...PAUSED, by: 'person' } }, 'Paused with its child'],
    ['the pause of the house', { pause: { ...PAUSED, by: 'house' } }, 'Whole house paused'],
    ['waiting for someone to sign in', { pending: true }, 'No internet yet'],
    ['not being filtered', { ignored: true }, 'Not filtered'],
  ] as const)('has no button where it would do nothing: %s', async (_what, over, says) => {
    show([childDevice(over)]);

    const row = within(await screen.findByRole('list', { name: "Alex's devices" }));
    expect(row.getByText(says)).toBeInTheDocument();
    expect(row.queryByRole('button')).not.toBeInTheDocument();
  });

  it('gives them a known device, keeping its other settings', async () => {
    const saved = serveKnown({ kind: 'user', id: 2, label: 'Ben' });
    show([childDevice()]);

    await pickLaptop();
    expect(
      await screen.findByText("It is Ben's now. It gets Alex's rules instead."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Give it to Alex' }));

    await waitFor(() => {
      expect(saved).toEqual([{ assignment: 'user:1' }]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('combobox', { name: 'Device' })).not.toBeInTheDocument();
    });
  });

  it('offers only devices that are not theirs yet', async () => {
    serveKnown({ kind: 'none', id: null, label: null });
    show([childDevice()]);

    await userEvent.click(await screen.findByRole('button', { name: 'Add a device' }));
    await userEvent.click(await screen.findByRole('combobox', { name: 'Device' }));

    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Laptop']);
  });

  it('warns that a device OptiGate does not filter will be filtered', async () => {
    serveKnown({ kind: 'ignored', id: null, label: null });
    show();

    expect(await screen.findByText('No devices yet.')).toBeInTheDocument();
    await pickLaptop();

    expect(await screen.findByText(/It isn't filtered now\./)).toBeInTheDocument();
  });
});
