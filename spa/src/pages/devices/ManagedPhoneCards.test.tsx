import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { ManagedPhone } from '@/api/endpoints/awayFromHome';
import type { DeviceDetail } from '@/api/endpoints/devices';
import { useUiStore } from '@/stores/uiStore';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { DeviceDetailPage } from './DeviceDetailPage';
import { HEARTBEAT, managedPhone, peer } from './phoneFixtures';
import { PHONE_SECTIONS, rememberedAs } from './sections';

const detail = (managed: ManagedPhone | null, over: Partial<DeviceDetail> = {}): DeviceDetail => ({
  device: {
    id: 1,
    mac_address: 'aa:bb:cc:dd:ee:01',
    label: "Alex's phone",
    manufacturer: null,
    current_hostname: null,
    current_ip: '192.168.1.200',
    network_last_seen: '2026-11-03T12:00:00Z',
    binding_source: null,
    online: true,
    last_seen_at: null,
    has_app: true,
    created_at: null,
    assignment: { kind: 'user', id: 5, label: 'Alex' },
    ignored: false,
    group_ignored: false,
    effective_ignored: false,
    bump_enabled: false,
    bypass_login: false,
    group_bypass_login: false,
    dns_pin_enforce: false,
    user_dns_pin_enforce: false,
    pause: null,
    pending: false,
    needs_owner: false,
  },
  on_now: [],
  assignment: 'user:5',
  assignment_options: [],
  schedules: [],
  blocked_categories: [],
  holiday: null,
  alerts: [],
  away: { enabled: true, peer: managed && peer(), managed, app_ready: true },
  dns_pinning_checking: true,
  ...over,
});

const serve = (body: DeviceDetail) => {
  server.use(
    http.get('/api/v1/devices/1', () => HttpResponse.json(body)),
    http.get('/api/v1/safety-alerts', () => HttpResponse.json({ alerts: [] })),
  );
};

/** The page as a parent first sees it: every group closed. */
const renderClosed = async (body: DeviceDetail, hash = '') => {
  serve(body);
  const utils = renderWithRouter(
    [{ path: '/devices/:deviceId', element: <DeviceDetailPage /> }],
    `/devices/1${hash}`,
  );
  await screen.findByRole('heading', { name: "Alex's phone", level: 1 });
  return utils;
};

/** The page with every group open. */
const renderPhone = async (managed: ManagedPhone, over: Partial<DeviceDetail> = {}) => {
  for (const section of PHONE_SECTIONS) {
    useUiStore.getState().setSectionOpen(rememberedAs(section), true);
  }
  return renderClosed(detail(managed, over));
};

describe('a managed phone (internal #684)', () => {
  it('has the same top card as any device, above its groups (internal #771)', async () => {
    await renderClosed(detail(managedPhone()));

    expect(screen.getByText('Alex. Phone with the OptiGate app. Online.')).toBeInTheDocument();
    // Not to be read as "Pause phone" below, which stops its apps too.
    const pause = screen.getByRole('button', { name: "Pause the internet on Alex's phone" });
    expect(pause).toHaveTextContent(/^Pause the internet$/);
    expect(screen.getByRole('link', { name: "Open Alex's page" })).toHaveAttribute(
      'href',
      '/users/5?from=device:1',
    );
    expect(screen.queryByText('About this device')).toBeNull();
  });

  it('a managed phone shows what the app reports instead of the VPN setup buttons', async () => {
    await renderPhone(managedPhone());

    const table = screen.getByRole('table', { name: 'OptiGate app' });
    expect(table).toHaveTextContent('On: the VPN stays on');
    expect(table).toHaveTextContent('80%, never put to sleep');
    expect(table).toHaveTextContent('1.0.0');
    expect(screen.queryByRole('button', { name: 'New QR code' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Turn off' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Manage this phone' })).toBeNull();
  });

  it('a paused one says its internet can be turned back on', async () => {
    const data = detail(managedPhone());
    await renderClosed({
      ...data,
      device: { ...data.device, pause: { by: 'device', since: '2026-11-03T12:00:00Z' } },
    });

    expect(
      screen.getByRole('button', { name: "Turn the internet back on for Alex's phone" }),
    ).toHaveTextContent(/^Turn the internet back on$/);
  });

  it('says when a managed phone reported its protection off', async () => {
    await renderPhone(managedPhone({ protection: 'off', protection_alert_open: true }));

    expect(screen.getByRole('table', { name: 'OptiGate app' })).toHaveTextContent(
      "Off: the VPN's always-on or lockdown was turned off",
    );
    expect(screen.getByText(/protection was changed/)).toBeInTheDocument();
  });

  it('asks before removing management, then waits for the phone', async () => {
    const calls: string[] = [];
    server.use(
      http.delete('/api/v1/devices/1/managed', () => {
        calls.push('remove');
        return HttpResponse.json({
          notice: {
            code: 'managed.removal_requested',
            text: 'Asked.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    await renderPhone(managedPhone());

    await userEvent.click(screen.getByRole('button', { name: 'Remove management' }));
    const confirm = await screen.findByRole('dialog', {
      name: 'Remove management from this phone?',
    });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Remove management' }));

    await waitFor(() => {
      expect(calls).toEqual(['remove']);
    });
  });

  it('forgets a lost phone only after saying what that does to one still in use (internal #819)', async () => {
    let forgotten = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/forget', () => {
        forgotten += 1;
        return HttpResponse.json({
          notice: { code: 'managed.forgotten', text: 'Forgotten.', params: {}, level: 'success' },
        });
      }),
    );
    await renderPhone(managedPhone({ removal_requested_at: '2026-11-03T12:00:00Z' }));

    await userEvent.click(screen.getByRole('button', { name: 'Forget this phone' }));
    const confirm = await screen.findByRole('dialog', { name: "Forget Alex's phone?" });
    expect(confirm).toHaveTextContent('left without internet until someone removes OptiGate on it');
    expect(forgotten).toBe(0);
    await userEvent.click(within(confirm).getByRole('button', { name: 'Forget this phone' }));

    await waitFor(() => {
      expect(forgotten).toBe(1);
    });
  });

  it('says when deep sleep can still delay an Unrestricted phone (internal #446)', async () => {
    await renderPhone(managedPhone({ heartbeat: { ...HEARTBEAT, doze_exempt: false } }));

    expect(screen.getByRole('table', { name: 'OptiGate app' })).toHaveTextContent(
      '80%, Unrestricted, but deep sleep can delay its reports',
    );
  });

  it('says which app update the phone refused (internal #599)', async () => {
    const refused = { update_refused_version: '0.1.120', update_refused_reason: 'other_key' };
    await renderPhone(managedPhone({ heartbeat: { ...HEARTBEAT, ...refused } }));

    expect(
      screen.getByText(
        "This phone couldn't install version 0.1.120: it is signed with another key than the app on the phone.",
      ),
    ).toBeInTheDocument();
  });

  it('says nothing about updates while the phone refused none', async () => {
    await renderPhone(managedPhone({ heartbeat: HEARTBEAT }));

    expect(screen.queryByText(/couldn't install version/)).not.toBeInTheDocument();
  });

  it('pauses a phone after asking, and then offers lock or end (internal #449)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/hold', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: { code: 'managed.hold.paused', text: 'Paused.', params: {}, level: 'success' },
        });
      }),
    );
    await renderPhone(managedPhone());

    await userEvent.click(screen.getByRole('button', { name: 'Pause phone' }));
    const confirm = await screen.findByRole('dialog', { name: "Pause Alex's phone?" });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Pause phone' }));

    await waitFor(() => {
      expect(sent).toEqual([{ hold: 'pause' }]);
    });
  });

  it('a locked phone says so and unlocks without asking (internal #448)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/hold', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: { code: 'managed.hold.ended', text: 'Ended.', params: {}, level: 'success' },
        });
      }),
    );
    await renderPhone(managedPhone({ hold: { level: 'lock', since: '2026-11-03T12:00:00Z' } }));

    expect(screen.getByText(/Alex's phone is locked: only calls work/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pause instead' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Lock/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Unlock' }));

    await waitFor(() => {
      expect(sent).toEqual([{ hold: null }]);
    });
  });

  it('bedtime turned off on the phone shows, and a parent turns it back on', async () => {
    let ended = false;
    server.use(
      http.delete('/api/v1/devices/1/managed/screen-time-off', () => {
        ended = true;
        return HttpResponse.json({
          notice: {
            code: 'managed.screen_time_back_on',
            text: 'Back on.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    await renderPhone(managedPhone({ screen_time_off_until: '2026-11-03T22:30:00Z' }));

    expect(
      screen.getByText(
        /Bedtime and downtime are off until .*, turned off on the phone with the parent code/,
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn back on' }));

    await waitFor(() => {
      expect(ended).toBe(true);
    });
  });

  it("a removal already asked for can't be asked again", async () => {
    await renderPhone(managedPhone({ removal_requested_at: '2026-11-03T12:00:00Z' }));

    expect(screen.getByText(/Waiting for the phone to remove management/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove management' })).toBeDisabled();
  });
  it('shows the parent code only after the admin password, and the QR on request (internal #484)', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/devices/1/managed/parent-code', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: {
            code: 'managed.parent_code_shown',
            text: 'Type it.',
            params: {},
            level: 'success',
          },
          code: '492039',
          seconds_left: 21,
          authenticator_qr: 'data:image/svg+xml;base64,PHN2Zy8+',
        });
      }),
    );
    await renderPhone(managedPhone());

    await userEvent.click(screen.getByRole('button', { name: 'Show parent code' }));
    const dialog = await screen.findByRole('dialog', { name: "Parent code for Alex's phone" });
    expect(dialog).not.toHaveTextContent('492039');
    await userEvent.type(within(dialog).getByLabelText(/Admin password/), 'secret-pass');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show code' }));

    expect(await within(dialog).findByLabelText('Parent code')).toHaveTextContent('492039');
    expect(sent).toEqual([{ admin_password: 'secret-pass' }]);
    expect(dialog).toHaveTextContent('It changes in 21 seconds');
    expect(within(dialog).queryByRole('img')).toBeNull();
    await userEvent.click(
      within(dialog).getByRole('button', { name: 'Add to an authenticator app' }),
    );
    expect(within(dialog).getByRole('img', { name: /authenticator app/ })).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: 'Done' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(document.body).not.toHaveTextContent('492039');
  });

  it('a phone without a parent code says why and offers nothing to show', async () => {
    await renderPhone(managedPhone({ parent_code: false }));

    expect(screen.getByText(/This phone has no parent code/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show parent code' })).toBeNull();
  });

  const header = (name: RegExp) => screen.getByRole('button', { name });

  it('keeps status, lock, USB debugging and alerts in view, and every group closed', async () => {
    const managed = managedPhone({
      debugging: { until: null },
      safety: { scanning: true },
      location: { sharing: true, unlocked: false },
      apps: { person: { id: 5, name: 'Alex' }, on: true, apps: [] },
    });
    await renderClosed(detail(managed));

    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual([
      'Status',
      'Pause or lock',
      'USB debugging',
      'Safety alerts',
      'Screen time0 schedules',
      'Apps0 approved',
      'Safety scanningOn',
      'Location and messagesLocation sharing is on',
      'Phone and connectionApp 1.0.0',
      'Device settingsAlex',
    ]);
    expect(screen.getByText('Protection is on')).toBeInTheDocument();
    expect(screen.getByText('Battery 80%')).toBeInTheDocument();
    for (const name of [/^Screen time/, /^Apps/, /^Safety scanning/, /^Device settings/]) {
      expect(header(name)).toHaveAttribute('aria-expanded', 'false');
    }
    expect(screen.queryByRole('button', { name: 'Remove management' })).toBeNull();
  });

  it('opens a group and remembers it', async () => {
    await renderClosed(detail(managedPhone()));

    await userEvent.click(header(/^Device settings/));

    expect(await screen.findByRole('button', { name: 'Remove management' })).toBeInTheDocument();
    expect(useUiStore.getState().openSections['device-device-settings']).toBe(true);
  });

  it('counts on the closed headers what waits for a parent', async () => {
    const app = {
      package: 'com.example.game',
      label: 'Game',
      preloaded: false,
      pausable: true,
      decision: null,
      review: false,
      first_seen_at: null,
      on_phone: true,
    };
    const managed = managedPhone({
      apps: {
        person: { id: 5, name: 'Alex' },
        on: true,
        apps: [app, { ...app, package: 'com.example.chess', label: 'Chess', decision: 'approved' }],
      },
      limits: {
        days: [120, 120, 120, 120, 120, 120, 120],
        apps: [],
        known: [],
        today: { date: '2026-11-03', minutes: 120, used: 40, extra: 0 },
        requests: [{ id: 1, package: null, label: null, created_at: '2026-11-03T12:00:00Z' }],
        answers: [],
        usage_access: true,
      },
      safety: { scanning: true },
      heartbeat: { ...HEARTBEAT, safety_state: 'degraded', safety_reasons: ['no_texts'] },
    });
    const body = detail(managed);
    await renderClosed({
      ...body,
      device: { ...body.device, pause: { by: 'device', since: '2026-11-03T12:00:00Z' } },
    });

    expect(header(/^Screen time/)).toHaveTextContent('Today: 40 of 120 minutes used');
    expect(header(/^Screen time/)).toHaveTextContent('1 request for time');
    expect(header(/^Screen time/)).toHaveTextContent('Internet paused');
    expect(header(/^Apps/)).toHaveTextContent('1 approved');
    expect(header(/^Apps/)).toHaveTextContent('1 waiting');
    expect(header(/^Safety scanning/)).toHaveTextContent('Needs attention');
  });

  it('a link to a group opens it and scrolls there', async () => {
    const scrolled: string[] = [];
    Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
      scrolled.push(this.id);
    };

    await renderClosed(detail(managedPhone()), '#connection');

    expect(header(/^Phone and connection/)).toHaveAttribute('aria-expanded', 'true');
    expect(header(/^Device settings/)).toHaveAttribute('aria-expanded', 'false');
    expect(scrolled).toEqual(['connection']);
  });

  it("doesn't call it protected or connected while Away from home is off", async () => {
    const data = detail(managedPhone());
    await renderClosed({ ...data, away: { ...data.away, enabled: false } });

    expect(screen.getByText('Protection is off')).toBeInTheDocument();
    expect(screen.getByText(/Away from home is off for the household/)).toBeInTheDocument();
    expect(screen.queryByText('Connected')).toBeNull();
    expect(screen.queryByText('Protection is on')).toBeNull();
  });

  it('warns at the top when protection is off, before any alert went out', async () => {
    await renderClosed(detail(managedPhone({ protection: 'off' })));

    expect(screen.getByRole('alert')).toHaveTextContent("This phone's protection is off");
    expect(screen.getByText('Protection is off')).toBeInTheDocument();
  });

  it('warns at the top while an emergency bypass is on', async () => {
    const active = {
      since: '2026-11-03T12:00:00Z',
      until: null,
      code: 'parent_code' as const,
      restore_requested: false,
    };
    await renderClosed(
      detail(managedPhone({ protection: 'bypassed', bypass: { active, recent: [] } })),
    );

    expect(screen.getByRole('alert')).toHaveTextContent(/filtering is off on the phone since/);
    expect(screen.getByRole('button', { name: 'Restore filtering now' })).toBeInTheDocument();
    expect(screen.getByText('Filtering is off: emergency bypass')).toBeInTheDocument();
    expect(screen.queryByText('Protection is on')).toBeNull();
  });

  it('the setup dialog stays to say so when the phone has just been set up', async () => {
    await renderClosed(detail(null));
    server.use(
      http.post('/api/v1/devices/1/managed/enrolment', () => {
        serve(detail(managedPhone()));
        return HttpResponse.json({
          notice: { code: 'managed.code_ready', text: 'Scan.', params: {}, level: 'success' },
          qr: 'data:image/svg+xml;base64,PHN2Zy8+',
          expires_at: '2026-11-03T12:15:00Z',
        });
      }),
    );

    await userEvent.click(
      screen.getByRole('button', { name: 'Change: Protection away from home' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show the QR code' }));

    expect(await within(dialog).findByText(/Alex's phone is set up/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Done' }));
    expect(await screen.findByText('Protection is on')).toBeInTheDocument();
  });

  it('asks before a code that cuts off the phone another parent set up meanwhile (internal #819)', async () => {
    const sent: unknown[] = [];
    await renderClosed(detail(null));
    server.use(
      http.post('/api/v1/devices/1/managed/enrolment', async ({ request }) => {
        const body = (await request.json()) as { replace: boolean };
        sent.push(body);
        if (!body.replace) {
          serve(detail(managedPhone()));
          return HttpResponse.json(
            { error: { code: 'managed.replaces_phone', text: 'Already managed.' } },
            { status: 409 },
          );
        }
        return HttpResponse.json({
          notice: { code: 'managed.code_ready', text: 'Scan.', params: {}, level: 'success' },
          qr: 'data:image/svg+xml;base64,PHN2Zy8+',
          expires_at: '2026-11-03T12:15:00Z',
        });
      }),
    );

    await userEvent.click(
      screen.getByRole('button', { name: 'Change: Protection away from home' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Show the QR code' }));
    const confirm = await screen.findByRole('dialog', { name: "Set up Alex's phone again?" });
    expect(confirm).toHaveTextContent('the phone it manages now is cut off');
    expect(sent).toEqual([{ replace: false }]);
    await userEvent.click(within(confirm).getByRole('button', { name: 'Set up again' }));

    // The code stays: the phone managed now is not the one being set up.
    expect(await screen.findByRole('img', { name: /enrolment code/ })).toBeInTheDocument();
    expect(sent).toEqual([{ replace: false }, { replace: true }]);
    expect(screen.queryByText(/Alex's phone is set up/)).toBeNull();
  });
});
