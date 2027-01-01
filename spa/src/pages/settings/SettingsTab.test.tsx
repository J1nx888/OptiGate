import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { settingsApi, settingsKeys } from '@/api/endpoints/settings';
import { updateKeys, type UpdatesView } from '@/api/endpoints/updates';
import { ApiError } from '@/api/errors';
import { useAuthStore } from '@/auth/authStore';
import { noUpdates } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { SettingsTab } from './SettingsTab';
import { notice, serveSettings, settings } from './testSettings';

const renderTab = (path = '/system?tab=settings') =>
  renderPage(<SettingsTab />, { path, pattern: '/system' });

/** The row of one setting, by its name. */
async function findRow(name: string) {
  const title = await screen.findByText((_text, element) =>
    Boolean(element?.id && element.textContent === name),
  );
  const row = title.closest('li');
  if (!row) throw new Error(`${name} has no row`);
  return row;
}

/** What one of its buttons opens under it. */
async function openRow(name: string, button = 'Change') {
  const row = within(await findRow(name));
  await userEvent.click(row.getByRole('button', { name: `${button}: ${name}` }));
  return row;
}

async function confirmDialog(label: string) {
  const dialog = await screen.findByRole('dialog');
  await userEvent.click(within(dialog).getByRole('button', { name: label }));
  await waitFor(() => {
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('SettingsTab', () => {
  it('a sign-in name changed elsewhere meanwhile shows in the open form', async () => {
    serveSettings();
    const { queryClient } = renderTab();
    const row = await openRow('Your sign-in');
    const stored = settings();
    serveSettings({ ...stored, security: { ...stored.security, admin_username: 'parent' } });
    await act(() => queryClient.invalidateQueries());
    expect(await row.findByDisplayValue('parent')).toBeInTheDocument();
  });

  it('says how each setting is now', async () => {
    serveSettings();
    renderTab();
    expect(await findRow('Look')).toHaveTextContent('Match this device');
    expect(await findRow('Your sign-in')).toHaveTextContent('You sign in as admin');
    expect(await findRow('Time zone')).toHaveTextContent('Eastern Time (America/New_York)');
    expect(await findRow('Home addresses')).toHaveTextContent('192.168.1.0/24');
    expect(await findRow('Look for new devices')).toHaveTextContent('Every 60 minutes');
    expect(await findRow('Help page for a device without internet')).toHaveTextContent(
      'http://optigate.home',
    );
    expect(await findRow('Certificate')).toHaveTextContent('Good until September 2036');
    expect(await findRow('Remove devices not seen for long')).toHaveTextContent('Off');
    expect(await findRow("Send traffic under OptiGate's own address")).toHaveTextContent('Off');
    expect(await findRow('Watch for filtering interruptions')).toHaveTextContent('On');
  });

  it('the version row says when the last check failed, and still names a newer version', async () => {
    serveSettings();
    let updates: UpdatesView = { ...noUpdates, checked_at: '2026-12-20T16:00:00Z' };
    server.use(
      http.get('/api/v1/updates', () => HttpResponse.json(updates)),
      http.post('/api/v1/updates/check', () => {
        updates = { ...updates, check_error: "GitHub couldn't be reached" };
        return HttpResponse.json(
          {
            error: {
              code: 'updates.check_failed',
              text: "The check failed: GitHub couldn't be reached",
              params: { error: "GitHub couldn't be reached" },
            },
          },
          { status: 502 },
        );
      }),
    );
    const { queryClient } = renderTab();
    const row = await findRow('OptiGate version');
    await waitFor(() => {
      expect(row).toHaveTextContent('2.0.0, the newest');
    });
    await userEvent.click(within(row).getByRole('button', { name: 'Check now' }));
    await waitFor(() => {
      expect(row).toHaveTextContent('2.0.0. The last check for a newer version failed');
    });

    updates = {
      ...updates,
      update_available: true,
      latest: { version: '2.0.1', published_at: null, notes: '', url: '', has_apk: false },
    };
    await queryClient.invalidateQueries({ queryKey: updateKeys.all });
    await waitFor(() => {
      expect(row).toHaveTextContent(
        '2.0.0. 2.0.1 is available. The last check for a newer version failed',
      );
    });
  });

  it('finds a setting by its name, its heading or how it is now', async () => {
    serveSettings();
    const user = userEvent.setup();
    renderTab();
    await findRow('Look');
    const names = () =>
      screen.getAllByRole('listitem').map((row) => row.querySelector('[id]')?.textContent);
    const find = screen.getByRole('searchbox', { name: 'Find a setting' });
    await user.type(find, 'time zone');
    expect(names()).toEqual(['Time zone']);
    await user.clear(find);
    await user.type(find, 'for experts');
    expect(names()).toEqual([
      "Send traffic under OptiGate's own address",
      'Watch for filtering interruptions',
    ]);
    await user.clear(find);
    await user.type(find, '192.168.1');
    expect(names()).toEqual(['Home addresses']);
    await user.clear(find);
    await user.type(find, 'nothing like it');
    expect(screen.getByText('No setting has that in its name.')).toBeInTheDocument();
  });

  it('a link opens the setting it names', async () => {
    serveSettings();
    renderTab('/system?tab=settings#help-page');
    expect(await screen.findByRole('textbox', { name: 'Address' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Local network ranges' })).toBeNull();
  });

  it('a network setting saves alone, so another one saved elsewhere stays', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderTab();
    const addresses = await openRow('Home addresses');
    const ranges = addresses.getByRole('textbox', { name: 'Local network ranges' });
    await user.clear(ranges);
    await user.type(ranges, '10.0.0.0/8');
    // Left unsaved while another one is changed: it isn't sent along.
    const ownAddress = await openRow("Send traffic under OptiGate's own address");
    await user.click(ownAddress.getByRole('checkbox', { name: 'Masquerade intercepted traffic' }));
    await user.click(ownAddress.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toHaveLength(1);
    });
    await user.click(addresses.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toHaveLength(2);
    });
    expect(writes).toEqual([
      ['PUT /settings/network', { snat_enabled: true }],
      ['PUT /settings/network', { local_network: '10.0.0.0/8' }],
    ]);
  });

  it('the help page sends its address alone: the zone stays as stored (internal #463)', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderTab();
    const helpPage = await openRow('Help page for a device without internet');
    await user.clear(helpPage.getByRole('textbox', { name: 'Address' }));
    await user.type(helpPage.getByRole('textbox', { name: 'Address' }), 'gate');
    await user.click(helpPage.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([['PUT /settings/household', { optigate_hostname_prefix: 'gate' }]]);
    });
  });

  it('a field error from the server lands under that field', async () => {
    serveSettings();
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
    renderTab();
    const network = await openRow('Home addresses');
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
    const writes = serveSettings();
    const user = userEvent.setup();
    renderTab();
    const security = await openRow('Your sign-in');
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
    // Every change asks for the current password (internal #463).
    expect(await security.findByText('Enter your current password.')).toBeInTheDocument();
    expect(writes).toEqual([]);
    await user.type(security.getByLabelText(/^Current password/), 'old pass');
    await user.click(security.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([
        [
          'PUT /settings/admin',
          {
            admin_username: 'parent',
            admin_password: 'long new pass',
            current_password: 'old pass',
          },
        ],
      ]);
    });
    await waitFor(() => {
      expect(useAuthStore.getState().username).toBe('parent');
    });
    expect(security.getByLabelText('New password')).toHaveValue('');
    expect(security.getByLabelText(/^Current password/)).toHaveValue('');
  });

  it('CA regenerate and upload ask first; upload sends both files', async () => {
    const writes = serveSettings();
    // jsdom's XHR can't send a File inside FormData; check the call instead
    // (e2e covers the real multipart request).
    const uploadCa = vi.spyOn(settingsApi, 'uploadCa').mockResolvedValue({
      notice: { code: 'settings.ca.replaced', text: 'Replaced.', params: {}, level: 'warning' },
    });
    const user = userEvent.setup();
    renderTab();
    const security = await openRow('Certificate');
    expect(security.getByText(/CN=OptiGate CA/)).toBeInTheDocument();
    expect(security.getByRole('link', { name: "Download OptiGate's certificate" })).toHaveAttribute(
      'href',
      '/ca-cert',
    );

    await user.click(security.getByRole('button', { name: /Regenerate \(create/ }));
    const regenerate = security.getByRole('button', { name: 'Regenerate CA certificate' });
    // Every CA change asks for the admin password.
    expect(regenerate).toBeDisabled();
    const [regeneratePassword, uploadPassword] = security.getAllByLabelText(/Your admin password/);
    if (!regeneratePassword || !uploadPassword)
      throw new Error('both CA forms ask for the password');
    await user.type(regeneratePassword, 'admin-pass');
    await user.click(regenerate);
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
    expect(upload).toBeDisabled();
    await user.type(uploadPassword, 'admin-pass');
    await user.click(upload);
    await confirmDialog('Replace the certificate');
    await waitFor(() => {
      expect(uploadCa).toHaveBeenCalledTimes(1);
    });
    const sent = uploadCa.mock.calls[0]?.[0];
    expect([sent?.cert.name, sent?.key.name, sent?.adminPassword]).toEqual([
      'ca.crt',
      'ca.key',
      'admin-pass',
    ]);
    expect(writes).toEqual([
      [
        'POST /settings/ca-cert/regenerate',
        { ca_org: 'OptiGate', ca_common_name: 'OptiGate CA', admin_password: 'admin-pass' },
      ],
    ]);
  });

  it('stale devices: table, cleanup asks first, and blank days turns it off', async () => {
    const writes = serveSettings(
      settings({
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
    renderTab();
    expect(await findRow('Remove devices not seen for long')).toHaveTextContent(
      '1 not seen in 30 days',
    );
    const data = await openRow('Remove devices not seen for long', 'See them');
    const table = data.getByRole('table', { name: 'Outdated devices' });
    expect(within(table).getByRole('row', { name: /Old tablet/ })).toHaveTextContent('Alex');
    expect(data.getByText(/devices? currently not seen in over 30 days/)).toBeInTheDocument();
    await user.click(data.getByRole('button', { name: 'Clean up 1 now' }));
    await confirmDialog('Delete');
    await openRow('Remove devices not seen for long');
    await user.clear(await data.findByRole('spinbutton', { name: 'Days' }));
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
    serveSettings();
    const { createObjectURL, click } = stubDownload();
    const blob = new Blob(['zip']);
    const download = vi
      .spyOn(settingsApi, 'downloadBackup')
      .mockResolvedValue({ blob, filename: 'optigate-backup-20261009T120000Z.zip' });
    const user = userEvent.setup();
    renderTab();
    const data = await openRow('Backup', 'Download');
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
    serveSettings();
    stubDownload();
    const download = vi
      .spyOn(settingsApi, 'downloadBackup')
      .mockResolvedValue({ blob: new Blob(['zip']), filename: 'optigate-config-only.zip' });
    const user = userEvent.setup();
    renderTab();
    const data = await openRow('Backup', 'Download');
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
    serveSettings();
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
    renderTab();
    const data = await openRow('Backup', 'Download');
    await user.click(data.getByRole('radio', { name: 'Configuration only' }));
    await user.type(data.getByLabelText('Your admin password'), 'nope');
    await user.click(data.getByRole('button', { name: 'Download backup' }));
    expect(await data.findByText("That isn't the admin password.")).toBeInTheDocument();
    expect(click).not.toHaveBeenCalled();
  });

  const NO_CHANGES = {
    format_version: 8,
    carries_switches: true,
    changes: [],
    phones: [],
    skipped: [],
    token: 'tok-1',
  };
  const RESTORED = {
    notice: {
      code: 'settings.restore.done',
      text: 'Configuration restored.',
      params: {},
      level: 'success' as const,
    },
  };

  it('restore reads the file first, then restores it only after Agree', async () => {
    serveSettings();
    const preview = vi.spyOn(settingsApi, 'previewRestore').mockResolvedValue(NO_CHANGES);
    const restore = vi.spyOn(settingsApi, 'restore').mockResolvedValue(RESTORED);
    const user = userEvent.setup();
    const { queryClient } = renderTab();
    const refreshed = vi.spyOn(queryClient, 'invalidateQueries');
    const data = await openRow('Backup', 'Restore');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.type(data.getByLabelText(/^Your admin password/), 'admin-pw');
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Restore this backup?' }));
    expect(dialog.getByText(/Anything not in the file is deleted/)).toBeInTheDocument();
    expect(
      dialog.getByText('No integration is turned on or off, for the household or for any person.'),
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
    expect(restore.mock.calls[0]?.[0].admin_password).toBe('admin-pw');
    expect(await screen.findByText('Configuration restored.')).toBeInTheDocument();
    // A restore can change anything: every query refreshes (internal #463).
    await waitFor(() => {
      expect(refreshed).toHaveBeenCalledWith({ queryKey: [] });
    });
  });

  it('restore lists every integration switch it will flip, and Cancel restores nothing', async () => {
    serveSettings();
    vi.spyOn(settingsApi, 'previewRestore').mockResolvedValue({
      format_version: 7,
      carries_switches: false,
      skipped: ['Example', 'Other'],
      token: 'tok-2',
      phones: [
        { name: "Ava's phone", kept: true },
        { name: "Ben's phone", kept: true },
        { name: "Zoe's phone", kept: false },
      ],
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
    renderTab();
    const data = await openRow('Backup', 'Restore');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.type(data.getByLabelText(/^Your admin password/), 'admin-pw');
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    const dialog = within(await screen.findByRole('dialog', { name: 'Restore this backup?' }));
    expect(dialog.getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^These phones will have no internet until .*: Zoe's phone\./),
      expect.stringMatching(/^The phones .* stay as they are, .*: Ava's phone and Ben's phone\./),
      expect.stringMatching(/^YouTube integration is turned off\. Nobody is restricted by it/),
      'YouTube integration is switched off for Jordan. They are not restricted by it.',
      expect.stringMatching(
        /^Crunchyroll integration is turned on\..*Nobody is signed out of Crunchyroll\.$/,
      ),
      'Crunchyroll integration is switched on for Alex, Sam. While it is on, they can use only what you approved.',
      expect.stringMatching(/^This backup was made before integration switches were saved\./),
      "This backup also holds settings for Example, Other, which this install doesn't have. They are left out; everything else is restored.",
    ]);
    await user.click(dialog.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(restore).not.toHaveBeenCalled();
    expect(data.getByText('backup.zip')).toBeInTheDocument();
  });

  it('restore reports a wrong passphrase under its field, before asking anything', async () => {
    serveSettings();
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
    renderTab();
    const data = await openRow('Backup', 'Restore');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.type(data.getByLabelText(/^Your admin password/), 'admin-pw');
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
    serveSettings();
    vi.spyOn(settingsApi, 'previewRestore').mockRejectedValue(
      new ApiError(400, 'settings.restore.corrupt', "That backup's config.json is corrupted.", {}),
    );
    const user = userEvent.setup();
    renderTab();
    const data = await openRow('Backup', 'Restore');
    await user.upload(data.getByLabelText('Backup file (.zip)'), new File(['z'], 'backup.zip'));
    await user.type(data.getByLabelText(/^Your admin password/), 'admin-pw');
    await user.click(data.getByRole('button', { name: 'Restore from backup' }));
    expect(await screen.findByText("That backup's config.json is corrupted.")).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('a background refresh keeps what is being typed (internal #463)', async () => {
    serveSettings();
    const user = userEvent.setup();
    const { queryClient } = renderTab();
    const discovery = await openRow('Look for new devices');
    const network = await openRow('Home addresses');
    const ranges = network.getByRole('textbox', { name: 'Local network ranges' });
    await user.clear(ranges);
    await user.type(ranges, '10.0.0.0/8');
    // A sweep ran in the meantime: only its status changed.
    const swept = settings();
    swept.network = {
      ...swept.network,
      sweep_status: { last_run_at: '2026-10-05T12:00:00Z', host_count: 42 },
    };
    server.use(http.get('/api/v1/settings', () => HttpResponse.json(swept)));
    await queryClient.invalidateQueries({ queryKey: settingsKeys.view });
    await waitFor(() => {
      expect(discovery.getByText(/42/)).toBeInTheDocument();
    });
    expect(ranges).toHaveValue('10.0.0.0/8');
    expect(ranges).toBeInTheDocument();
  });

  it('auto-detects the time zone once, only when it was never saved', async () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
      ...new Intl.DateTimeFormat().resolvedOptions(),
      timeZone: 'America/New_York',
    });
    let zone: string | null = null;
    const household = () => ({
      household_time_zone: zone ?? 'UTC',
      household_time_zone_unset: zone === null,
      optigate_hostname_prefix: 'gate',
    });
    const saved: unknown[] = [];
    serveSettings();
    server.use(
      http.get('/api/v1/settings', () => HttpResponse.json(settings({ household: household() }))),
      http.put<never, { household_time_zone: string }>(
        '/api/v1/settings/household',
        async ({ request }) => {
          const body = await request.json();
          saved.push(body);
          zone = body.household_time_zone;
          return notice('settings.saved', 'Saved.');
        },
      ),
    );
    const { queryClient } = renderTab();
    expect(
      // A load, a detect, a save and a notice: more than findBy's default
      // second when the whole suite runs with coverage.
      await screen.findByText(
        "Detected your device's time zone (America/New_York) and set it as the default.",
        {},
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
    expect(saved).toEqual([{ household_time_zone: 'America/New_York' }]);

    // Another zone saved afterwards is what the row says.
    await settingsApi.saveHousehold({ household_time_zone: 'America/Chicago' });
    await queryClient.invalidateQueries({ queryKey: settingsKeys.view });
    await waitFor(async () => {
      expect(await findRow('Time zone')).toHaveTextContent('Central Time (America/Chicago)');
    });
    expect(saved).toHaveLength(2);
  });

  it('does not auto-detect once a zone is saved, or for a zone the server lacks', async () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({
      ...new Intl.DateTimeFormat().resolvedOptions(),
      timeZone: 'Mars/Base',
    });
    const writes = serveSettings(
      settings({
        household: {
          household_time_zone: 'UTC',
          household_time_zone_unset: true,
          optigate_hostname_prefix: 'x',
        },
      }),
    );
    renderTab();
    await findRow('Time zone');
    await new Promise((r) => setTimeout(r, 50));
    expect(writes).toEqual([]);
  });

  it('shows the rewrite status once it loads', async () => {
    serveSettings();
    renderTab();
    await openRow('Help page for a device without internet');
    expect(await screen.findByText('live — answers 192.168.1.200')).toBeInTheDocument();
  });

  it('the troubleshooting status says why the address is not answering', async () => {
    serveSettings();
    server.use(
      http.get('/api/v1/settings/optigate-rewrite-status', () =>
        HttpResponse.json({ status: 'dns_down', host: 'optigate.home', address: '192.168.1.200' }),
      ),
    );
    renderTab();
    await openRow('Help page for a device without internet');
    expect(
      await screen.findByText(
        "not answering — OptiGate's DNS server isn't running the newest DNS policy (see Health)",
      ),
    ).toBeInTheDocument();
  });

  it('Appearance forces light or dark for this browser', async () => {
    serveSettings();
    const user = userEvent.setup();
    renderTab();
    await openRow('Look');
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

  it('long explanations stay behind More details', async () => {
    serveSettings();
    const user = userEvent.setup();
    renderTab();
    const network = await openRow('Home addresses');
    const more = network.getByRole('button', { name: 'More details' });
    expect(more).toHaveAttribute('aria-expanded', 'false');
    await user.click(more);
    expect(network.getByRole('button', { name: 'Fewer details' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
  });

  it.each([
    ['on', true, 'On, but it does nothing until Home addresses is set'],
    ['off', false, 'Off'],
  ])('without home addresses, what needs them and is %s says so', async (_state, on, words) => {
    const network = {
      ...settings().network,
      local_network: '',
      network_sweep_enabled: on,
      snat_enabled: on,
    };
    serveSettings(settings({ network }));
    renderTab();
    for (const name of ['Look for new devices', "Send traffic under OptiGate's own address"]) {
      expect(await findRow(name)).toHaveTextContent(new RegExp(`^${name}${words}Change$`));
    }
  });

  it('the run-now button is off without a network range', async () => {
    serveSettings(settings({ network: { ...settings().network, local_network: '' } }));
    renderTab();
    const sweep = await openRow('Look for new devices');
    expect(sweep.getByRole('button', { name: 'Run now' })).toBeDisabled();
    expect(sweep.getByText(/Nothing to sweep/)).toBeInTheDocument();
  });
});
