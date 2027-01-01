import { readFileSync } from 'node:fs';

import { expect, type Page, test } from '@playwright/test';

import { E2E_PASSWORD, expectNoA11yViolations, openMenu, runTag, seed } from './helpers';

const passphrase = 'e2e backup passphrase';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

/** One setting's row on System, with what a button of it opens. */
async function openSetting(page: Page, name: string, button = 'Change') {
  const open = page.getByRole('button', { name: `${button}: ${name}`, exact: true });
  if ((await open.getAttribute('aria-expanded')) !== 'true') await open.click();
  return page.getByRole('listitem').filter({ has: open });
}

/** One of the Rules page's folding sections, opened. */
async function openFold(page: Page, title: string) {
  const header = page.getByRole('button', { name: new RegExp(`^${title}`) });
  if ((await header.getAttribute('aria-expanded')) !== 'true') await header.click();
  return page.locator('.MuiAccordion-root').filter({ has: header });
}

test('settings: Check a name asks the DNS App and shows its decision', async ({ page }) => {
  await page.goto('settings/filtering');
  await expect(page).toHaveURL(/\/app\/rules\?tab=filters$/);
  await expectNoA11yViolations(page); // everything folded
  const check = await openFold(page, 'Check a name');
  await check.getByRole('textbox', { name: 'Name' }).fill('e2e-check.example');
  await check.getByRole('button', { name: 'Check', exact: true }).click();
  // The e2e server's stand-in DNS App allows every name.
  const result = check.getByRole('region', { name: 'Check result' });
  await expect(result.getByRole('heading', { name: 'Allowed' })).toBeVisible();
  await expect(result).toContainText("Checked for a device OptiGate doesn't know, query type A");
  await expectNoA11yViolations(page);
});

test('settings: find one, network field error then save, catalog, look, devices, backup', async ({
  page,
  isMobile,
}, testInfo) => {
  await page.goto('no-such-page');
  const nav = await openMenu(page, isMobile);
  await nav.getByRole('link', { name: 'System' }).click();
  await page.getByRole('tab', { name: 'Settings' }).click();
  await expect(page).toHaveURL(/\/app\/system\?tab=settings$/);
  await expect(page.getByRole('heading', { name: 'Your home network', level: 2 })).toBeVisible();
  await expectNoA11yViolations(page);
  const find = page.getByRole('searchbox', { name: 'Find a setting' });
  await find.fill('certif');
  await expect(page.getByRole('main').getByRole('listitem')).toHaveCount(1);
  await expect(page.getByRole('link', { name: "Download OptiGate's certificate" })).toBeVisible();
  await find.fill('');

  // A bad network range is reported under the field; nothing is saved.
  const network = await openSetting(page, 'Home addresses');
  const range = network.getByRole('textbox', { name: 'Local network ranges' });
  await expectNoA11yViolations(page);
  await range.fill('192.168.1.0/24, nope');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(network.getByText("'nope' isn't a network address")).toBeVisible();
  await range.fill('192.168.1.200');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, /Saved\.$/);
  await expect(range).toHaveValue('192.168.1.200/32');
  // Back to blank: other specs expect no LAN restriction.
  await range.fill('');
  await network.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, /LAN restriction disabled/);

  await page.goto('rules#category-catalog');
  const catalog = page.locator('.MuiAccordion-root').filter({
    has: page.getByRole('button', { name: /^Ready-made lists/, expanded: true }),
  });
  const region = catalog.getByRole('checkbox', { name: /for one region/ });
  await region.check();
  await catalog.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  await page.reload();
  await expect(region).toBeChecked();
  await region.uncheck();
  await catalog.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');

  // Look: forced dark survives a reload, and passes axe.
  await page.goto('settings');
  await expect(page).toHaveURL(/\/app\/system\?tab=settings$/);
  await openSetting(page, 'Look');
  await page
    .getByRole('group', { name: 'Appearance' })
    .getByRole('button', { name: 'Dark' })
    .click();
  await page.reload();
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(15, 23, 42)');
  await expectNoA11yViolations(page);
  await openSetting(page, 'Look');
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
  const old = 'Remove devices not seen for long';
  const stale = await openSetting(page, old);
  await stale.getByRole('spinbutton', { name: 'Days' }).fill('30');
  await stale.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, 'Saved.');
  await expect(stale).toContainText(/\d+ not seen in 30 days/);
  await openSetting(page, old, 'See them');
  await expect(
    stale
      .getByRole('table', { name: 'Outdated devices' })
      .getByRole('row', { name: `E2E old tablet ${tag}` }),
  ).toBeVisible();
  await stale.getByRole('button', { name: /^Clean up \d+ now$/ }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, /^Removed \d+ devices?\.$/);
  await expect(stale.getByText(/0 devices currently not seen/)).toBeVisible();
  await openSetting(page, old);
  await stale.getByRole('spinbutton', { name: 'Days' }).fill('');
  await stale.getByRole('button', { name: 'Save', exact: true }).click();
  await expectNotice(page, /cleanup is now off/);

  // A full backup needs a passphrase and the admin password again; then
  // restore the same file.
  await page.goto('settings/backup');
  await expectNoA11yViolations(page);
  const backup = await openSetting(page, 'Backup', 'Download');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  await expect(backup.getByText('Use at least 12 characters.')).toBeVisible();
  await expect(backup.getByText('Enter your admin password.')).toBeVisible();
  await backup.getByLabel('Backup passphrase', { exact: true }).fill(passphrase);
  await backup.getByLabel('Backup passphrase again').fill(passphrase);
  await backup.getByLabel('Your admin password').fill('not-the-password');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  await expect(backup.getByText("That isn't the admin password.")).toBeVisible();
  // That wrong password counts against the sign-in limits; repeated runs
  // would lock the admin login without this.
  expect((await page.request.post('/e2e-only/forget-failed-logins')).ok()).toBe(true);
  await backup.getByLabel('Your admin password').fill(E2E_PASSWORD);
  const download = page.waitForEvent('download');
  await backup.getByRole('button', { name: 'Download backup' }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^optigate-backup-\d{8}T\d{6}Z\.zip$/);
  await expectNotice(page, /^Backup downloaded\. Keep the passphrase/);
  const path = await file.path();
  const restore = await openSetting(page, 'Backup', 'Restore');
  // The row shows both parts until the first has folded away.
  await expect(backup.getByRole('button', { name: 'Download backup' })).toHaveCount(0);
  await restore.getByLabel('Backup file (.zip)').setInputFiles({
    name: 'backup.zip',
    mimeType: 'application/zip',
    buffer: readFileSync(path),
  });
  // A restore asks for the admin password again too (internal #463).
  await restore.getByLabel('Your admin password').fill(E2E_PASSWORD);
  // Without its passphrase the file isn't even read: nothing to agree to.
  await restore.getByRole('button', { name: 'Restore from backup' }).click();
  await expect(restore.getByText(/^This backup's secrets are encrypted\./)).toBeVisible();
  await expect(page.getByRole('dialog')).toBeHidden();
  await expectNoA11yViolations(page);
  await restore.getByLabel('Backup passphrase').fill(passphrase);
  // Step two: what it will change (here, no integration switch), then Agree.
  await restore.getByRole('button', { name: 'Restore from backup' }).click();
  const agree = page.getByRole('dialog', { name: 'Restore this backup?' });
  await expect(agree.getByText(/^No integration is turned on or off/)).toBeVisible();
  await expectNoA11yViolations(page);
  await agree.getByRole('button', { name: 'Agree' }).click();
  await expectNotice(page, /^Configuration restored\./);
  // Same login in the backup: still signed in.
  await page.goto('settings/security');
  const signIn = await openSetting(page, 'Your sign-in');
  await expect(signIn.getByRole('form', { name: 'Dashboard admin login' })).toBeVisible();
  await expectNoA11yViolations(page);
});

test('settings: the OptiGate version shows a failed upgrade and asks for the password to go back', async ({
  page,
}) => {
  // As the banner that says there is a newer version links to it.
  await page.goto('settings/general#updates');
  const updates = page
    .getByRole('listitem')
    .filter({ has: page.getByRole('button', { name: 'Change: OptiGate version' }) });
  await expect(updates).toContainText(': Failed');
  await expect(updates).toContainText('Running OptiGate 2.0.0.');
  await expect(updates).toContainText('setup.sh stopped with an error (exit 1)');
  await updates.getByRole('button', { name: 'Go back to 2.0.0' }).click();
  const dialog = page.getByRole('dialog', { name: 'Go back to OptiGate 2.0.0?' });
  await dialog.getByLabel('Admin password').fill('not the password');
  await dialog.getByRole('button', { name: 'Go back to 2.0.0' }).click();
  await expect(dialog.getByText("That isn't the admin password.")).toBeVisible();
  await expectNoA11yViolations(page);
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toBeHidden();
});
