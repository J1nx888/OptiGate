import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import {
  type AppPhone,
  type AwayView,
  awayApi,
  type ProtectedDevice,
} from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AwayTab } from './AwayTab';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

function peer(over: Partial<ProtectedDevice> = {}): ProtectedDevice {
  return {
    device_id: 1,
    label: "Alex's phone",
    mac_address: 'aa:bb:cc:dd:ee:01',
    address: '10.214.0.2',
    status: 'connected',
    status_changed_at: '2026-11-03T12:00:00Z',
    last_handshake_at: '2026-11-03T12:00:00Z',
    at_home: true,
    alerted_at: null,
    protection: 'on',
    acknowledged_at: null,
    ...over,
  };
}

function view(over: Partial<AwayView> = {}): AwayView {
  return {
    setup: {
      enabled: true,
      endpoint: 'home.example.net:51820',
      range: '10.214.0.0/24',
      not_seen_minutes: 15,
      asleep_minutes: 60,
      default_port: 51820,
    },
    alerts: { server: 'https://ntfy.sh', topic_set: true, token_set: false },
    ddns: {
      token_set: true,
      name: 'home.example.net',
      address: '203.0.113.7',
      updated_at: '2026-11-03T11:00:00Z',
      checked_at: '2026-11-03T12:00:00Z',
      error: '',
      upkeep: 'kept',
    },
    devices: [
      peer(),
      peer({
        device_id: 2,
        label: "Sam's tablet",
        status: 'not_seen',
        at_home: false,
        alerted_at: '2026-11-03T12:15:00Z',
      }),
      peer({ device_id: 3, label: 'Spare phone', status: 'pending', last_handshake_at: null }),
    ],
    app: null,
    ...over,
  };
}

/** What is known of a name, for a public address that is a number. */
const NUMBER = {
  ...view().ddns,
  name: '',
  address: '',
  updated_at: '',
  checked_at: '',
};

function serve(body: AwayView) {
  server.use(http.get('/api/v1/away-from-home', () => HttpResponse.json(body)));
}

const phoneRow = async (name: string) => {
  const list = await screen.findByRole('list', { name: 'Phones protected away from home' });
  const row = within(list).getByText(name).closest('li');
  if (!row) throw new Error('no row');
  return row;
};

/** Opens a setting. */
async function change(setting: string) {
  const button = await screen.findByRole('button', { name: `Change: ${setting}` });
  await userEvent.click(button);
  const row = button.closest('li');
  if (!row) throw new Error('no row');
  return within(row);
}

describe('AwayTab', () => {
  it('says when the box lost its key, and makes a new one only after asking', async () => {
    const made = vi.fn();
    serve(view({ setup: { ...view().setup, key_unreadable: true } }));
    server.use(
      http.post('/api/v1/away-from-home/box-key', () => {
        made();
        return notice('away.key_made', 'The box has a new key.');
      }),
    );
    renderPage(<AwayTab />);

    expect(await screen.findByText("This box can't read its own key")).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Make a new key' }));
    const dialog = await screen.findByRole('dialog', { name: 'Make a new key?' });
    expect(dialog).toHaveTextContent('until you remove OptiGate on it');
    expect(made).not.toHaveBeenCalled();

    await userEvent.click(within(dialog).getByRole('button', { name: 'Make a new key' }));
    await waitFor(() => {
      expect(made).toHaveBeenCalledOnce();
    });
  });

  it('says nothing of the key while it works', async () => {
    serve(view());
    renderPage(<AwayTab />);

    await phoneRow("Alex's phone");
    expect(screen.queryByText("This box can't read its own key")).not.toBeInTheDocument();
  });

  it('lists each protected device with its status and where it is', async () => {
    serve(view());
    renderPage(<AwayTab />);

    const sam = await phoneRow("Sam's tablet");
    expect(sam).toHaveTextContent(/Not seen for \d+ \w+\. You were alerted Nov 3, /);
    expect(sam).toHaveTextContent('It may be off or out of signal, or its VPN was turned off.');
    const alex = await phoneRow("Alex's phone");
    expect(alex).toHaveTextContent('Protected');
    expect(alex).toHaveTextContent(/At home\. Checked in \d+ \w+ ago\./);
    expect(alex).not.toHaveTextContent('VPN was turned off');
    const spare = await phoneRow('Spare phone');
    expect(spare).toHaveTextContent('Waiting for the phone');
    expect(spare).toHaveTextContent('Scan the QR code on the device and turn its tunnel on.');
  });

  it('acknowledges a Not seen device and shows which are acknowledged', async () => {
    const acknowledged: string[] = [];
    serve(
      view({
        devices: [
          peer(),
          peer({ device_id: 2, label: "Sam's tablet", status: 'not_seen' }),
          peer({
            device_id: 4,
            label: 'Test phone',
            status: 'not_seen',
            acknowledged_at: '2026-11-09T12:00:00Z',
          }),
        ],
      }),
    );
    server.use(
      http.post('/api/v1/devices/:id/away/acknowledge', ({ params }) => {
        acknowledged.push(String(params.id));
        return notice('away.acknowledged', 'Acknowledged.');
      }),
    );
    renderPage(<AwayTab />);

    const alex = await phoneRow("Alex's phone");
    expect(within(alex).queryByRole('button')).not.toBeInTheDocument();
    const testPhone = await phoneRow('Test phone');
    expect(testPhone).toHaveTextContent('Acknowledged');
    expect(within(testPhone).queryByRole('button')).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole('button', { name: "Acknowledge that Sam's tablet is not seen" }),
    );
    await waitFor(() => {
      expect(acknowledged).toEqual(['2']);
    });
  });

  it('saves the setup with the minutes as a number', async () => {
    const bodies: unknown[] = [];
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/setup', async ({ request }) => {
        bodies.push(await request.json());
        return notice('away.setup_saved', 'Saved.');
      }),
    );
    renderPage(<AwayTab />);

    const setup = await change('Protection away from home');
    const minutes = setup.getByLabelText('Alert after not seen for (minutes)');
    await userEvent.clear(minutes);
    await userEvent.type(minutes, '30');
    await userEvent.click(setup.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(bodies).toEqual([
        {
          enabled: true,
          endpoint: 'home.example.net:51820',
          range: '10.214.0.0/24',
          not_seen_minutes: 30,
          asleep_minutes: 60,
        },
      ]);
    });
  });

  it("a saved setup refreshes the parents' own phones too (internal #463)", async () => {
    let adminPhoneLoads = 0;
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/setup', () => notice('away.setup_saved', 'Saved.')),
      http.get('/api/v1/admin-phones', () => {
        adminPhoneLoads++;
        return HttpResponse.json({
          enabled: false,
          ready: { away_on: true, endpoint_set: true, alerts_set: true, dashboard_reachable: true },
          address: 'https://192.168.1.200:8787',
          phones: [],
        });
      }),
    );
    renderPage(<AwayTab />);
    const setup = await change('Protection away from home');
    await waitFor(() => {
      expect(adminPhoneLoads).toBe(1);
    });

    await userEvent.click(setup.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(adminPhoneLoads).toBe(2);
    });
  });

  it('shows a refused address next to its field', async () => {
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/setup', () =>
        HttpResponse.json(
          {
            error: {
              code: 'away.bad_host',
              text: "That isn't a host name like home.example.net.",
              params: {},
              field: 'endpoint',
            },
          },
          { status: 400 },
        ),
      ),
    );
    renderPage(<AwayTab />);
    const setup = await change('Protection away from home');
    await userEvent.click(setup.getByRole('button', { name: 'Save' }));

    expect(
      await screen.findByText("That isn't a host name like home.example.net."),
    ).toBeInTheDocument();
  });

  it('never sends a blank topic or token, so the stored ones are kept', async () => {
    const bodies: unknown[] = [];
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/alerts', async ({ request }) => {
        bodies.push(await request.json());
        return notice('away.alerts_saved', 'Saved.');
      }),
    );
    renderPage(<AwayTab />);

    const alerts = await change('Alerts to your phone');
    await userEvent.type(alerts.getByLabelText('Access token'), 'tk_new');
    await userEvent.click(alerts.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(bodies).toEqual([{ server: 'https://ntfy.sh', token: 'tk_new' }]);
    });
    expect(alerts.getByText('Saved and hidden. Type a new one to replace it.')).toBeInTheDocument();
  });

  it('clears the topic or the token, each only when one is saved (internal #463)', async () => {
    const bodies: unknown[] = [];
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/alerts', async ({ request }) => {
        bodies.push(await request.json());
        return notice('away.alerts_saved', 'Saved.');
      }),
    );
    renderPage(<AwayTab />);
    const alerts = await change('Alerts to your phone');

    expect(alerts.getByRole('button', { name: 'Clear the token' })).toBeDisabled();
    await userEvent.click(alerts.getByRole('button', { name: 'Clear the topic' }));

    await waitFor(() => {
      expect(bodies).toEqual([{ server: 'https://ntfy.sh', topic: '' }]);
    });
  });

  it('sends a test alert only once a topic is saved', async () => {
    let tested = 0;
    serve(view({ alerts: { server: 'https://ntfy.sh', topic_set: false, token_set: false } }));
    server.use(
      http.post('/api/v1/away-from-home/alerts/test', () => {
        tested += 1;
        return notice('away.test_sent', 'Test alert sent.');
      }),
    );
    renderPage(<AwayTab />);
    const alerts = await change('Alerts to your phone');

    expect(alerts.getByRole('button', { name: 'Send a test alert' })).toBeDisabled();
    expect(tested).toBe(0);
  });

  it("shows where the endpoint's name points and the last failure", async () => {
    serve(view({ ddns: { ...view().ddns, upkeep: 'failed', error: 'deSEC refused the token' } }));
    renderPage(<AwayTab />);
    expect(await screen.findByText('The last check failed')).toBeInTheDocument();
    const ddns = await change('Home address');

    expect(ddns.getByText('Name: home.example.net')).toBeInTheDocument();
    expect(ddns.getByText(/Points at 203\.0\.113\.7 since/)).toBeInTheDocument();
    expect(ddns.getByText('Last check failed: deSEC refused the token')).toBeInTheDocument();
  });

  it('saves a new deSEC token and removes a stored one', async () => {
    const bodies: unknown[] = [];
    serve(view());
    server.use(
      http.put('/api/v1/away-from-home/ddns', async ({ request }) => {
        bodies.push(await request.json());
        return notice('away.ddns_saved', 'Saved.');
      }),
    );
    renderPage(<AwayTab />);

    const ddns = await change('Home address');
    await userEvent.type(ddns.getByLabelText('deSEC token'), 'example-desec-token-0001');
    await userEvent.click(ddns.getByRole('button', { name: 'Save' }));
    await userEvent.click(ddns.getByRole('button', { name: 'Remove token' }));

    await waitFor(() => {
      expect(bodies).toEqual([{ token: 'example-desec-token-0001' }, { token: '' }]);
    });
  });

  it.each([
    ['kept', 'Kept up to date'],
    ['not_kept', 'Not kept up to date by OptiGate'],
    ['waiting', 'Not checked yet'],
    [null, 'Not set yet'],
  ] as const)('says how a public address given as a number stands: %s', async (upkeep, says) => {
    serve(view({ ddns: { ...NUMBER, upkeep } }));
    renderPage(<AwayTab />);

    const button = await screen.findByRole('button', { name: 'Change: Home address' });
    const row = button.closest('li');
    if (!row) throw new Error('no row');
    expect(within(row).getByText(says)).toBeInTheDocument();
  });

  it("knows the address's name while protection is off, and that nothing keeps it", async () => {
    serve(
      view({
        setup: { ...view().setup, enabled: false },
        ddns: { ...NUMBER, name: 'home.example.net', upkeep: 'not_kept' },
      }),
    );
    renderPage(<AwayTab />);

    const row = await change('Home address');
    expect(row.getByText('Not kept up to date by OptiGate')).toBeInTheDocument();
    expect(row.getByText('Name: home.example.net')).toBeInTheDocument();
    expect(row.queryByText(/The box checks within a minute/)).toBeNull();
  });

  it('asks for a name before a token can do anything', async () => {
    serve(view({ ddns: NUMBER }));
    renderPage(<AwayTab />);

    const ddns = await change('Home address');
    expect(ddns.getByText(/Set the public address, .* to a name first\./)).toBeInTheDocument();
  });

  it('uploads the chosen APK', async () => {
    // jsdom's XHR can't send a File inside FormData; check the call instead.
    const upload = vi.spyOn(awayApi, 'uploadApp').mockResolvedValue({
      notice: { code: 'managed.app.uploaded', text: 'Ready.', params: {}, level: 'success' },
    });
    serve(view());
    renderPage(<AwayTab />);
    const app = await change('The OptiGate app');

    expect(app.getByText(/No app uploaded yet\./)).toBeInTheDocument();
    expect(app.getByRole('button', { name: 'Upload' })).toBeDisabled();

    const apk = new File(['apk bytes'], 'optigate-signed.apk', {
      type: 'application/vnd.android.package-archive',
    });
    await userEvent.upload(app.getByLabelText('Choose APK'), apk);
    expect(app.getByText('optigate-signed.apk')).toBeInTheDocument();
    expect(app.getByRole('button', { name: 'Upload' })).toBeEnabled();
    await userEvent.click(app.getByRole('button', { name: 'Upload' }));

    await waitFor(() => {
      expect(upload).toHaveBeenCalledTimes(1);
    });
    expect(upload.mock.calls[0]?.[0].name).toBe('optigate-signed.apk');
  });

  describe('the phones the app goes to (internal #599)', () => {
    const MB = 1024 * 1024;
    const phone = (over: Partial<AppPhone> = {}): AppPhone => ({
      device_id: 1,
      label: "Alex's phone",
      app_version: '0.1.118',
      max_bytes: null,
      refused: null,
      ...over,
    });
    const show = async (...app_phones: AppPhone[]) => {
      serve(view({ app_phones }));
      renderPage(<AwayTab />);
      return change('The OptiGate app');
    };
    const choose = async (app: Awaited<ReturnType<typeof show>>, size: number) => {
      const apk = new File(['apk'], 'optigate.apk', {
        type: 'application/vnd.android.package-archive',
      });
      Object.defineProperty(apk, 'size', { value: size });
      await userEvent.upload(app.getByLabelText('Choose APK'), apk);
    };

    it('lists each with its version', async () => {
      const app = await show(
        phone(),
        phone({ device_id: 2, label: 'Spare', app_version: '0.1.1' }),
      );

      expect(app.getByText("Alex's phone has version 0.1.118.")).toBeInTheDocument();
      expect(app.getByText('Spare has version 0.1.1.')).toBeInTheDocument();
      expect(app.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('says which update a phone refused and why', async () => {
      const app = await show(phone({ refused: { version: '0.1.120', reason: 'no_room' } }));

      expect(app.getByRole('alert')).toHaveTextContent(
        "Alex's phone couldn't install version 0.1.120: the phone hasn't enough free storage.",
      );
    });

    it('shows a reason it does not know as the phone said it', async () => {
      const app = await show(phone({ refused: { version: '0.1.120', reason: 'a_new_one' } }));

      expect(app.getByRole('alert')).toHaveTextContent(
        "Alex's phone couldn't install version 0.1.120: a_new_one.",
      );
    });

    it('warns before the upload about a phone without the room, and still lets it go', async () => {
      const app = await show(
        phone({ max_bytes: 100 * MB - 1 }),
        phone({ device_id: 2, label: 'Spare', max_bytes: 100 * MB }),
        phone({ device_id: 3, label: 'Older app' }),
      );
      expect(app.queryByRole('alert')).not.toBeInTheDocument();
      await choose(app, 100 * MB);

      expect(app.getAllByRole('alert')).toHaveLength(1);
      expect(app.getByRole('alert')).toHaveTextContent(
        "Alex's phone can't take this 100 MB file: it has room for 99 MB.",
      );
      expect(app.getByRole('alert')).not.toHaveTextContent(/Spare|Older app/);
      expect(app.getByRole('button', { name: 'Upload' })).toBeEnabled();
    });

    it('warns about a phone with no room at all', async () => {
      const app = await show(phone({ max_bytes: 0 }));
      await choose(app, 1);

      expect(app.getByRole('alert')).toHaveTextContent('it has room for 0 MB');
    });
  });

  it('shows the release on the box and removes it after asking', async () => {
    let removed = 0;
    serve(
      view({
        app: {
          version_code: 42,
          version_name: '0.1.42',
          sha256: 'ab'.repeat(32),
          size: 18 * 1024 * 1024,
          signer_sha256: 'cd'.repeat(32),
          uploaded_at: '2026-11-09T19:00:00Z',
        },
      }),
    );
    server.use(
      http.delete('/api/v1/away-from-home/app', () => {
        removed += 1;
        return notice('managed.app.removed', 'Removed.');
      }),
    );
    renderPage(<AwayTab />);
    const app = await change('The OptiGate app');

    expect(app.getByText(/Version 0\.1\.42 \(build 42\)/)).toBeInTheDocument();
    expect(app.getByText('18.0 MB')).toBeInTheDocument();
    expect(app.getByRole('link', { name: 'Download setup kit' })).toHaveAttribute(
      'href',
      '/api/v1/away-from-home/app/setup-kit',
    );
    expect(app.getByRole('link', { name: 'Phone setup guide' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home/phone-setup',
    );
    expect(app.getByText(new RegExp('cd'.repeat(32)))).toBeInTheDocument();

    await userEvent.click(app.getByRole('button', { name: 'Remove from box' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }));

    await waitFor(() => {
      expect(removed).toBe(1);
    });
  });

  it.each([
    ['on', 'connected', 'Protected'],
    ['on', 'vpn_off', 'Asleep or VPN off'],
    ['off', 'connected', 'Protection is off'],
    ['bypassed', 'connected', 'Bypassed'],
    // A device with only the VPN app: nothing holds its VPN on.
    [null, 'connected', 'Connected'],
  ] as const)('protection %s while %s reads %s', async (protection, status, chip) => {
    serve(view({ devices: [peer({ protection, status })] }));
    renderPage(<AwayTab />);

    expect(within(await phoneRow("Alex's phone")).getByText(chip)).toBeInTheDocument();
  });

  it('never says Protected of a phone whose protection is off', async () => {
    serve(view({ devices: [peer({ protection: 'off' })] }));
    renderPage(<AwayTab />);

    const alex = await phoneRow("Alex's phone");
    expect(alex).toHaveTextContent('Protection is off');
    expect(alex).not.toHaveTextContent('Protected');
  });

  it('says only that protection is off while it is, whatever each phone was last', async () => {
    serve(view({ setup: { ...view().setup, enabled: false } }));
    renderPage(<AwayTab />);

    for (const name of ["Alex's phone", "Sam's tablet", 'Spare phone']) {
      expect((await phoneRow(name)).textContent).toBe(`${name}Protection is offOpen`);
    }
    expect(screen.getByText('Away from home is off for the household.')).toBeInTheDocument();
  });

  it('says how each setting stands before it is opened', async () => {
    const app = {
      version_code: 42,
      version_name: '0.1.42',
      sha256: '',
      size: 1,
      signer_sha256: '',
      uploaded_at: '2026-11-09T19:00:00Z',
    };
    const phone = (device_id: number, label: string, app_version: string): AppPhone => ({
      device_id,
      label,
      app_version,
      max_bytes: null,
      refused: null,
    });
    serve(view({ app, app_phones: [phone(1, 'Ava', '0.1.42'), phone(2, 'Ben', '0.1.41')] }));
    renderPage(<AwayTab />);

    const settings = await screen.findByRole('list', { name: 'Settings' });
    const says = within(settings)
      .getAllByRole('listitem')
      .map((row) => row.textContent);
    expect(says).toEqual([
      expect.stringMatching(/^Protection away from homeOn/),
      expect.stringMatching(/^Home addressKept up to date, checked \d+ \w+ ago/),
      expect.stringMatching(/^Alerts to your phoneOn/),
      expect.stringMatching(/^The OptiGate appVersion 0\.1\.42 is uploaded\. Not on it yet: Ben\./),
    ]);
  });

  it('offers a message to every phone once one has the app', async () => {
    serve(view());
    const { unmount } = renderPage(<AwayTab />);
    await phoneRow("Alex's phone");
    expect(screen.queryByRole('button', { name: 'Message every phone' })).toBeNull();
    unmount();

    serve(
      view({
        app_phones: [
          { device_id: 1, label: 'Ava', app_version: '1', max_bytes: null, refused: null },
        ],
      }),
    );
    renderPage(<AwayTab />);
    expect(await screen.findByRole('button', { name: 'Message every phone' })).toBeInTheDocument();
  });
});
