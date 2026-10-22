import { readFileSync } from 'node:fs';

import { expect, type Page, test } from '@playwright/test';

import { E2E_PASSWORD, expectNoA11yViolations, runTag, seed } from './helpers';

const passphrase = 'e2e backup passphrase';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

function card(page: Page, title: string) {
  return page
    .locator('.MuiCard-root')
    .filter({ has: page.getByRole('heading', { name: title, level: 2, exact: true }) });
}

test('settings: sub-pages, network field error then save, catalog, appearance, devices, backup', async ({
  page,
  isMobile,
}, testInfo) => {
  await page.goto('no-such-page');
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await nav.getByRole('button', { name: 'Settings' }).click();
  await expect(nav.getByRole('link', { name: 'Backup & restore' })).toBeVisible();
  await nav.getByRole('link', { name: 'Network' }).click();
  await expect(page).toHaveURL(/\/app\/settings\/network$/);
  await expect(page).toHaveTitle('Settings · Network · OptiGate');
  await expect(page.getByRole('heading', { name: 'Network settings', level: 2 })).toBeVisible();
  await expectNoA11yViolations(page);

  // A bad network range is reported under the field; nothing is saved.
  const network = card(page, 'Network settings');
  const range = network.getByRole('textbox', { name: 'Local network ranges' });
  await range.fill('192.168.1.0/24, nope');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(network.getByText("'nope' isn't a network address")).toBeVisible();
  await range.fill('192.168.1.200');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, 'Saved. Sweeping every 60 minute(s).');
  await expect(range).toHaveValue('192.168.1.200/32');
  // Back to blank: other specs expect no LAN restriction.
  await range.fill('');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, /LAN restriction disabled/);

  await page.goto('settings/filtering');
  await expectNoA11yViolations(page);
  const region = () =>
    card(page, 'Category Catalog').getByRole('checkbox', { name: /region-specific/ });
  await region().check();
  await card(page, 'Category Catalog').getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  await page.reload();
  await expect(region()).toBeChecked();
  await region().uncheck();
  await card(page, 'Category Catalog').getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');

  // Appearance (General): forced dark survives a reload, and passes axe.
  await page.goto('settings');
  await expect(page).toHaveURL(/\/app\/settings\/general$/);
  await page
    .getByRole('group', { name: 'Appearance' })
    .getByRole('button', { name: 'Dark' })
    .click();
  await page.reload();
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(15, 23, 42)');
  await expectNoA11yViolations(page);
  await page
    .getByRole('group', { name: 'Appearance' })
    .getByRole('button', { name: 'Match this device' })
    .click();

  // Outdated devices: one seeded for this attempt (last seen 90 days ago) is
  // listed and cleaned up, with any that an earlier failed attempt left.
  const tag = runTag(testInfo);
  await seed(page, 'old-device', tag);
  await page.goto('settings/devices');
  await expectNoA11yViolations(page);
  const stale = card(page, 'Remove outdated devices');
  await stale.getByRole('spinbutton', { name: 'Days' }).fill('30');
  await stale.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, 'Saved.');
  await expect(
    stale
      .getByRole('table', { name: 'Outdated devices' })
      .getByRole('row', { name: `E2E old tablet ${tag}` }),
  ).toBeVisible();
  await stale.getByRole('button', { name: /^Clean up \d+ now$/ }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, /^Removed \d+ devices?\.$/);
  await expect(stale.getByText(/0 devices currently not seen/)).toBeVisible();
  await stale.getByRole('spinbutton', { name: 'Days' }).fill('');
  await stale.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, /cleanup is now off/);

  // A full backup needs a passphrase and the admin password again; then
  // restore the same file.
  await page.goto('settings/backup');
  await expectNoA11yViolations(page);
  const backup = card(page, 'Download a backup');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  await expect(backup.getByText('Use at least 12 characters.')).toBeVisible();
  await expect(backup.getByText('Enter your admin password.')).toBeVisible();
  await backup.getByLabel('Backup passphrase', { exact: true }).fill(passphrase);
  await backup.getByLabel('Backup passphrase again').fill(passphrase);
  await backup.getByLabel('Your admin password').fill('not-the-password');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  await expect(backup.getByText("That isn't the admin password.")).toBeVisible();
  await backup.getByLabel('Your admin password').fill(E2E_PASSWORD);
  const download = page.waitForEvent('download');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^optigate-backup-\d{8}T\d{6}Z\.zip$/);
  await expectNotice(page, /^Backup downloaded\. Keep the passphrase/);
  const path = await file.path();
  const restore = card(page, 'Restore from a backup file');
  await restore.getByLabel('Backup file (.zip)').setInputFiles({
    name: 'backup.zip',
    mimeType: 'application/zip',
    buffer: readFileSync(path),
  });
  // Without its passphrase the file isn't even read: nothing to agree to.
  await restore.getByRole('button', { name: 'Restore from backup' }).click();
  await expect(restore.getByText(/^This backup's secrets are encrypted\./)).toBeVisible();
  await expect(page.getByRole('dialog')).toBeHidden();
  await expectNoA11yViolations(page);
  await restore.getByLabel('Backup passphrase').fill(passphrase);
  // Step two: what it will change (here, no integration switch), then Agree.
  await restore.getByRole('button', { name: 'Restore from backup' }).click();
  const agree = page.getByRole('dialog', { name: 'Restore this backup?' });
  await expect(agree.getByText(/^None is turned on or off/)).toBeVisible();
  await expectNoA11yViolations(page);
  await agree.getByRole('button', { name: 'Agree' }).click();
  await expectNotice(page, /^Configuration restored\./);
  // Same login in the backup: still signed in.
  await page.goto('settings/security');
  await expect(
    page.getByRole('heading', { name: 'Dashboard admin login', level: 2 }),
  ).toBeVisible();
  await expectNoA11yViolations(page);
});
