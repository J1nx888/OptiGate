import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { settingsApi, type SettingsView } from '@/api/endpoints/settings';
import { ApiError } from '@/api/errors';
import { useAuthStore } from '@/auth/authStore';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import {
  SettingsBackupPage,
  SettingsDevicesPage,
  SettingsFilteringPage,
  SettingsGeneralPage,
  SettingsNetworkPage,
  SettingsSecurityPage,
  SettingsTroubleshootingPage,
} from './SettingsPages';

/** Every Settings sub-page on one screen (each loads the same query). */
function AllSettings() {
  return (
    <>
      <SettingsGeneralPage />
      <SettingsSecurityPage />
      <SettingsFilteringPage />
      <SettingsNetworkPage />
      <SettingsTroubleshootingPage />
      <SettingsDevicesPage />
      <SettingsBackupPage />
    </>
  );
}

const notice = (code: string, text: string, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' }, ...extra });

const view = (over: Partial<SettingsView> = {}): SettingsView => ({
  security: {
    admin_username: 'admin',
    ca_cert: {
      subject: 'O=OptiGate, CN=OptiGate CA',
      expires: 'Sep  1 00:00:00 2036 GMT',
      fingerprint: 'AB:CD',
    },
  },
  catalog: { show_region_specific_categories: false, last_synced_at: null },
  filtering: {
    adguard_url: 'http://127.0.0.1:3000',
    adguard_configured: true,
    adguard_username: 'optigate-api',
    adguard_ui_url: 'http://localhost:3000',
    safesearch_enabled: false,
    block_page_mode: 'terminate',
  },
  network: {
    local_network: '192.168.1.0/24',
    network_sweep_enabled: true,
    network_sweep_interval_minutes: 60,
    arp_stall_detector_enabled: true,
    snat_enabled: false,
    sweep_status: { last_run_at: null, host_count: 0 },
    interception_controller_is_up: false,
  },
  household: {
    household_time_zone: 'America/New_York',
    household_time_zone_unset: false,
    optigate_hostname_prefix: 'optigate',
  },
  devices: { device_stale_days: null, stale_devices: [] },
  ...over,
});

/** Serves the page; records every write as [method path, body]. */
function serve(body: SettingsView = view()) {
  const writes: [string, unknown][] = [];
  const record = async (request: Request) => {
    const path = new URL(request.url).pathname.replace('/api/v1', '');
    const payload: unknown = await request.json();
    writes.push([`${request.method} ${path}`, payload]);
  };
  server.use(
    http.get('/api/v1/settings', () => HttpResponse.json(body)),
    http.get('/api/v1/settings/optigate-rewrite-status', () =>
      HttpResponse.json({
        live: true,
        status: 'live -- resolves to 192.168.1.200',
        host: 'optigate.home',
      }),
    ),
    http.all('/api/v1/settings/*', async ({ request }) => {
      await record(request);
      return notice('settings.saved', 'Saved.', { admin_username: 'parent' });
    }),
    http.post('/api/v1/devices/*', async ({ request }) => {
      await record(request);
      return notice('settings.saved', 'Saved.');
    }),
  );
  return writes;
}

const renderSettings = (path = '/settings') =>
  renderWithRouter(
    [
      { path: '/settings', element: <AllSettings /> },
      { path: '/devices/:id', element: <p>device page</p> },
    ],
    path,
  );

function card(title: string) {
  const root = screen.getByRole('heading', { name: title, level: 2 }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

async function findCard(title: string) {
  await screen.findByRole('heading', { name: title, level: 2 });
  return card(title);
}

async function confirmDialog(label: string) {
  const dialog = await screen.findByRole('dialog');
  await userEvent.click(within(dialog).getByRole('button', { name: label }));
  await waitFor(() => {
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('SettingsPage', () => {
  it('each form sends exactly its own section', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderSettings();
    await screen.findByRole('heading', { name: 'Network settings', level: 2 });

    const network = card('Network settings');
    await user.clear(network.getByRole('textbox', { name: 'Local network ranges' }));
    await user.type(network.getByRole('textbox', { name: 'Local network ranges' }), '10.0.0.0/8');
    await user.click(network.getByRole('checkbox', { name: 'Masquerade intercepted traffic' }));
    await user.click(network.getByRole('button', { name: 'Save' }));

    const filtering = card('Filtering options');
    await user.click(
      filtering.getByRole('checkbox', { name: 'Force SafeSearch & Restricted Mode' }),
    );
    await user.click(filtering.getByRole('button', { name: 'Save' }));

    const household = card('Memorable troubleshooting address');
    await user.clear(household.getByRole('textbox', { name: 'Address' }));
    await user.type(household.getByRole('textbox', { name: 'Address' }), 'gate');
    await user.click(household.getByRole('button', { name: 'Save' }));

    const catalog = card('Category Catalog');
    await user.click(catalog.getByRole('checkbox', { name: /region-specific/ }));
    await user.click(catalog.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(writes).toHaveLength(4);
    });
    expect(writes).toEqual([
      [
        'PUT /settings/network',
        {
          local_network: '10.0.0.0/8',
          network_sweep_enabled: true,
          network_sweep_interval_minutes: '60',
          arp_stall_detector_enabled: true,
          snat_enabled: true,
        },
      ],
      [
        'PUT /settings/filtering',
        {
          adguard_url: 'http://127.0.0.1:3000',
          safesearch_enabled: true,
          block_page_mode: 'terminate',
        },
      ],
      [
        'PUT /settings/household',
        { household_time_zone: 'America/New_York', optigate_hostname_prefix: 'gate' },
      ],
      ['PUT /settings/category-catalog', { show_region_specific_categories: true }],
    ]);
  });

  it('a field error from the server lands under that field', async () => {
    serve();
    server.use(
      http.put('/api/v1/settings/network', () =>
        HttpResponse.json(
          {
            error: {
              code: 'settings.network.bad_network',
              text: "'nope' isn't a network address like 192.168.1.0/24. Nothing was saved.",
              params: { token: 'nope' },
              field: 'local_network',
            },
          },
          { status: 400 },
        ),
      ),
    );
    const user = userEvent.setup();
    renderSettings();
    const network = await findCard('Network settings');
    await user.click(network.getByRole('button', { name: 'Save' }));
    expect(
      await network.findByText(
        "'nope' isn't a network address like 192.168.1.0/24. Nothing was saved.",
      ),
    ).toBeInTheDocument();
    expect(network.getByRole('textbox', { name: 'Local network ranges' })).toHaveAttribute(
      'aria-invalid',
      'true',
    );
  });

  it('admin login: blocks a colon here too, and a new name updates the session', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderSettings();
    const security = await findCard('Dashboard admin login');
    const name = security.getByRole('textbox', { name: 'Admin username' });
    await user.clear(name);
    await user.type(name, 'pa:rent');
    await user.click(security.getByRole('button', { name: 'Save' }));
    expect(await security.findByText('No colons or control characters.')).toBeInTheDocument();
    expect(writes).toEqual([]);
    await user.clear(name);
    await user.type(name, 'parent');
    await user.type(security.getByLabelText('New password'), 'long new pass');
    await user.click(security.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['PUT /settings/admin', { admin_username: 'parent', admin_password: 'long new pass' }],
      ]);
    });
    await waitFor(() => {
      expect(useAuthStore.getState().username).toBe('parent');
    });
    expect(security.getByLabelText('New password')).toHaveValue('');
  });

  it('CA regenerate and upload ask first; upload sends both files', async () => {
    const writes = serve();
    // jsdom's XHR can't send a File inside FormData; check the call instead
    // (e2e covers the real multipart request).
    const uploadCa = vi.spyOn(settingsApi, 'uploadCa').mockResolvedValue({
      notice: { code: 'settings.ca.replaced', text: 'Replaced.', params: {}, level: 'warning' },
    });
    const user = userEvent.setup();
    renderSettings();
    const security = await findCard('SSL-Bump CA certificate');
    expect(security.getByText(/CN=OptiGate CA/)).toBeInTheDocument();
    expect(security.getByRole('link', { name: 'Download CA certificate' })).toHaveAttribute(
      'href',
      '/ca-cert',
    );

    await user.click(security.getByRole('button', { name: /Regenerate \(create/ }));
    await user.click(security.getByRole('button', { name: 'Regenerate CA certificate' }));
    // Cancelled: nothing sent.
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }),
    );
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(writes).toEqual([]);
    await user.click(security.getByRole('button', { name: 'Regenerate CA certificate' }));
    await confirmDialog('Replace the certificate');

    await user.click(security.getByRole('button', { name: /Upload your own CA/ }));
    const upload = security.getByRole('button', { name: 'Upload and replace' });
    expect(upload).toBeDisabled();
    await user.upload(security.getByLabelText('Certificate (PEM)'), new File(['C'], 'ca.crt'));
    await user.upload(security.getByLabelText('Private key (PEM)'), new File(['K'], 'ca.key'));
    expect(security.getByText('ca.crt')).toBeInTheDocument();
    await user.click(upload);
    await confirmDialog('Replace the certificate');
    await waitFor(() => {
      expect(uploadCa).toHaveBeenCalledTimes(1);
    });
    const sent = uploadCa.mock.calls[0]?.[0];
    expect([sent?.cert.name, sent?.key.name]).toEqual(['ca.crt', 'ca.key']);
    expect(writes).toEqual([
      ['POST /settings/ca-cert/regenerate', { ca_org: 'OptiGate', ca_common_name: 'OptiGate CA' }],
    ]);
  });

  it('stale devices: table, cleanup asks first, and blank days turns it off', async () => {
    const writes = serve(
      view({
        devices: {
          device_stale_days: 30,
          stale_devices: [
            {
              id: 4,
              mac_address: 'aa:bb:cc:dd:ee:04',
              label: 'Old tablet',
              assignment: { kind: 'user', id: 5, label: 'Alex' },
              network_last_seen: '2026-07-01T12:00:00Z',
            },
          ],
        },
      }),
    );
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Remove outdated devices');
    const table = data.getByRole('table', { name: 'Outdated devices' });
    expect(within(table).getByRole('row', { name: /Old tablet/ })).toHaveTextContent('Alex');
    expect(data.getByText(/devices? currently not seen in over 30 days/)).toBeInTheDocument();
    await user.click(data.getByRole('button', { name: 'Clean up 1 now' }));
    await confirmDialog('Delete');
    await user.clear(data.getByRole('spinbutton', { name: 'Days' }));
    await user.click(data.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['POST /devices/cleanup-stale', {}],
        ['PUT /settings/device-stale-days', { device_stale_days: null }],
      ]);
    });
  });

  /** The browser side of a download, which jsdom doesn't have. */
  function stubDownload() {
    const createObjectURL = vi.fn(() => 'blob:backup');
    Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);
    return { createObjectURL, click };
  }

  it('a full backup checks the passphrase, then sends it with the admin password', async () => {
    serve();
    const { createObjectURL, click } = stubDownload();
    const blob = new Blob(['zip']);
    const download = vi
      .spyOn(settingsApi, 'downloadBackup')
      .mockResolvedValue({ blob, filename: 'optigate-backup-20261009T120000Z.zip' });
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Download a backup');
    expect(data.getByRole('radio', { name: 'Full backup (recommended)' })).toBeChecked();

    await user.type(data.getByLabelText('Backup passphrase'), 'too short');
    await user.type(data.getByLabelText('Backup passphrase again'), 'different');
    await user.click(data.getByRole('button', { name: 'Download backup' }));
    expect(await data.findByText('Use at least 12 characters.')).toBeInTheDocument();
    expect(data.getByText("The two passphrases don't match.")).toBeInTheDocument();
    expect(data.getByText('Enter your admin password.')).toBeInTheDocument();
    expect(download).not.toHaveBeenCalled();

    await user.clear(data.getByLabelText('Backup passphrase'));
    await user.type(data.getByLabelText('Backup passphrase'), 'correct horse battery');
    await user.clear(data.getByLabelText('Backup passphrase again'));
    await user.type(data.getByLabelText('Backup passphrase again'), 'correct horse battery');
    await user.type(data.getByLabelText('Your admin password'), 'admin-pw');
    await user.click(data.getByRole('button', { name: 'Download backup' }));
    await waitFor(() => {
      expect(download).toHaveBeenCalledWith({
        kind: 'full',
        passphrase: 'correct horse battery',
        admin_password: 'admin-pw',
      });
    });
    expect(await screen.findByText(/^Backup downloaded\. Keep the passphrase/)).toBeInTheDocument();
    expect(createObjectURL).toHaveBeenCalledWith(blob);
    expect(click).toHaveBeenCalledTimes(1);
    // Neither secret stays in the page.
    expect(data.getByLabelText('Backup passphrase')).toHaveValue('');
    expect(data.getByLabelText('Your admin password')).toHaveValue('');
  });

  it('a configuration-only backup asks for no passphrase', async () => {
    serve();
    stubDownload();
    const download = vi
      .spyOn(settingsApi, 'downloadBackup')
      .mockResolvedValue({ blob: new Blob(['zip']), filename: 'optigate-config-only.zip' });
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Download a backup');
    await user.click(data.getByRole('radio', { name: 'Configuration only' }));
    expect(data.queryByLabelText('Backup passphrase')).not.toBeInTheDocument();
    await user.type(data.getByLabelText('Your admin password'), 'admin-pw');
    await user.click(data.getByRole('button', { name: 'Download backup' }));
    await waitFor(() => {
      expect(download).toHaveBeenCalledWith({
        kind: 'config',
        passphrase: '',
        admin_password: 'admin-pw',
      });
    });
    expect(await screen.findByText('Backup downloaded.')).toBeInTheDocument();
  });

  it('a wrong admin password is reported under its field and nothing downloads', async () => {
    serve();
    const { click } = stubDownload();
    vi.spyOn(settingsApi, 'downloadBackup').mockRejectedValue(
      new ApiError(
        403,
        'settings.backup.wrong_password',
        "That isn't the admin password.",
        {},
        'admin_password',
      ),
    );
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Download a backup');
    await user.click(data.getByRole('radio', { name: 'Configuration only' }));
    await user.type(data.getByLabelText('Your admin password'), 'nope');
    await user.click(data.getByRole('button', { name: 'Download backup' }));
    expect(await data.findByText("That isn't the admin password.")).toBeInTheDocument();
    expect(click).not.toHaveBeenCalled();
  });

  const NO_CHANGES = { format_version: 8, carries_switches: true, changes: [], token: 'tok-1' };
  const RESTORED = {
    notice: {
      code: 'settings.restore.done',
      text: 'Configuration restored.',
      params: {},
      level: 'success' as const,
    },
  };

  it('restore reads the file first, then restores it only after Agree', async () => {
    serve();
    const preview = vi.spyOn(settingsApi, 'previewRestore').mockResolvedValue(NO_CHANGES);
    const restore = vi.spyOn(settingsApi, 'restore').mockResolvedValue(RESTORED);
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Restore from a backup file');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Restore this backup?' }));
    expect(dialog.getByText(/Anything not in the file is deleted/)).toBeInTheDocument();
    expect(
      dialog.getByText('None is turned on or off, for the household or for any person.'),
    ).toBeInTheDocument();
    expect(preview.mock.calls[0]?.[0].file.name).toBe('backup.zip');
    expect(restore).not.toHaveBeenCalled();
    await user.click(dialog.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(restore).toHaveBeenCalledTimes(1);
    });
    // The same file, with the token of what was agreed to.
    expect(restore.mock.calls[0]?.[0].file.name).toBe('backup.zip');
    expect(restore.mock.calls[0]?.[0].passphrase).toBe('');
    expect(restore.mock.calls[0]?.[0].token).toBe('tok-1');
    expect(await screen.findByText('Configuration restored.')).toBeInTheDocument();
  });

  it('restore lists every integration switch it will flip, and Cancel restores nothing', async () => {
    serve();
    vi.spyOn(settingsApi, 'previewRestore').mockResolvedValue({
      format_version: 7,
      carries_switches: false,
      token: 'tok-2',
      changes: [
        { integration: 'youtube', name: 'YouTube', enabled: false, person: null },
        { integration: 'youtube', name: 'YouTube', enabled: false, person: 'Jordan' },
        { integration: 'crunchyroll', name: 'Crunchyroll', enabled: true, person: null },
        { integration: 'crunchyroll', name: 'Crunchyroll', enabled: true, person: 'Alex' },
        { integration: 'crunchyroll', name: 'Crunchyroll', enabled: true, person: 'Sam' },
      ],
    });
    const restore = vi.spyOn(settingsApi, 'restore').mockResolvedValue(RESTORED);
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Restore from a backup file');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Restore this backup?' }));
    expect(dialog.getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^YouTube integration is turned off\. Nobody is restricted by it/),
      'YouTube integration is switched off for Jordan. They are not restricted by it.',
      expect.stringMatching(
        /^Crunchyroll integration is turned on\..*Nobody is signed out of Crunchyroll\.$/,
      ),
      'Crunchyroll integration is switched on for Alex, Sam. While it is on, they can use only what you approved.',
      expect.stringMatching(/^This backup was made before integration switches were saved\./),
    ]);
    await user.click(dialog.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(restore).not.toHaveBeenCalled();
    expect(data.getByText('backup.zip')).toBeInTheDocument();
  });

  it('restore reports a wrong passphrase under its field, before asking anything', async () => {
    serve();
    const preview = vi
      .spyOn(settingsApi, 'previewRestore')
      .mockRejectedValue(
        new ApiError(
          400,
          'settings.restore.wrong_passphrase',
          "That passphrase doesn't open this backup (or the file was changed). Nothing was restored.",
          {},
          'passphrase',
        ),
      );
    const restore = vi.spyOn(settingsApi, 'restore');
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Restore from a backup file');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.type(data.getByLabelText('Backup passphrase'), 'not the one');
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    expect(await data.findByText(/^That passphrase doesn't open this backup/)).toBeInTheDocument();
    expect(preview.mock.calls[0]?.[0].passphrase).toBe('not the one');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(restore).not.toHaveBeenCalled();
    // The file stays picked, ready for another try.
    expect(data.getByText('backup.zip')).toBeInTheDocument();
  });

  it('restore shows any other refusal of the file as a message', async () => {
    serve();
    vi.spyOn(settingsApi, 'previewRestore').mockRejectedValue(
      new ApiError(400, 'settings.restore.corrupt', "That backup's config.json is corrupted.", {}),
    );
    const user = userEvent.setup();
    renderSettings();
    const data = await findCard('Restore from a backup file');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    expect(await screen.findByText("That backup's config.json is corrupted.")).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('auto-detects the time zone once, only when it was never saved', async () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
      ...new Intl.DateTimeFormat().resolvedOptions(),
      timeZone: 'America/New_York',
    });
    const writes = serve(
      view({
        household: {
          household_time_zone: 'UTC',
          household_time_zone_unset: true,
          optigate_hostname_prefix: 'gate',
        },
      }),
    );
    renderSettings();
    expect(
      // A load, a detect, a save and a notice: more than findBy's default
      // second when the whole suite runs with coverage.
      await screen.findByText(
        "Detected your device's time zone (America/New_York) and set it as the default.",
        {},
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
    expect(writes).toEqual([
      [
        'PUT /settings/household',
        { household_time_zone: 'America/New_York', optigate_hostname_prefix: 'gate' },
      ],
    ]);
  });

  it('does not auto-detect once a zone is saved, or for a zone the server lacks', async () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
      ...new Intl.DateTimeFormat().resolvedOptions(),
      timeZone: 'Mars/Base',
    });
    const writes = serve(
      view({
        household: {
          household_time_zone: 'UTC',
          household_time_zone_unset: true,
          optigate_hostname_prefix: 'x',
        },
      }),
    );
    renderSettings();
    await screen.findByRole('heading', { name: 'Household time zone', level: 2 });
    await new Promise((r) => setTimeout(r, 50));
    expect(writes).toEqual([]);
  });

  it('shows the rewrite status once it loads', async () => {
    serve();
    renderSettings();
    expect(await screen.findByText('live -- resolves to 192.168.1.200')).toBeInTheDocument();
  });

  it('Appearance forces light or dark for this browser', async () => {
    serve();
    const user = userEvent.setup();
    renderSettings();
    const group = await screen.findByRole('group', { name: 'Appearance' });
    expect(within(group).getByRole('button', { name: 'Match this device' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await user.click(within(group).getByRole('button', { name: 'Dark' }));
    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute('data-dark');
    });
    expect(within(group).getByRole('button', { name: 'Dark' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await user.click(within(group).getByRole('button', { name: 'Light' }));
    await waitFor(() => {
      expect(document.documentElement).toHaveAttribute('data-light');
    });
  });

  it('each page opens with its one-line intro, long text behind More details', async () => {
    serve();
    const user = userEvent.setup();
    renderSettings();
    expect(
      await screen.findByText(
        'Which addresses count as your home network, and how OptiGate finds and handles devices on it.',
      ),
    ).toBeInTheDocument();
    const network = await findCard('Network settings');
    const more = network.getAllByRole('button', { name: 'More details' }).at(0);
    if (!more) throw new Error('no More details');
    expect(more).toHaveAttribute('aria-expanded', 'false');
    await user.click(more);
    expect(network.getByRole('button', { name: 'Fewer details' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
  });

  it('the run-now button is off without a network range', async () => {
    serve(view({ network: { ...view().network, local_network: '' } }));
    renderSettings();
    const sweep = await findCard('Discovery sweep status');
    expect(sweep.getByRole('button', { name: 'Run now' })).toBeDisabled();
    expect(sweep.getByText(/Nothing to sweep/)).toBeInTheDocument();
  });
});
