import { randomBytes } from 'node:crypto';

import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('devices: add, group via the bulk panel, skip login, remove, ignore, pause, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const mac = `aa:bb:cc:${randomBytes(3)
    .toString('hex')
    .replace(/(..)(?=.)/g, '$1:')}`;
  const group = `E2E group ${p}`;
  await page.goto('no-such-page');
  await apiPost(page, '/groups', { name: group });

  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: 'Devices' })
    .click();
  await expect(page).toHaveURL(/\/app\/devices$/);

  const add = page.getByRole('form', { name: 'Add a device' });
  await add.getByRole('textbox', { name: 'MAC address' }).fill(mac.toUpperCase());
  await add.getByRole('textbox', { name: 'Label' }).fill(`E2E device ${p}`);
  await add.getByRole('button', { name: 'Add device' }).click();
  await expectNotice(page, `Added ${mac}.`);
  // Search so the row is on the first page whatever else exists.
  await page.getByRole('searchbox', { name: /Search MAC/ }).fill(mac);
  await page.getByRole('button', { name: 'Search' }).click();
  const row = page.getByRole('row', { name: new RegExp(mac) });
  await expect(row).toContainText('Authenticated');
  await expectNoA11yViolations(page);

  // Bulk panel: into the group.
  await row.getByRole('checkbox').check();
  await page.getByRole('toolbar').getByRole('button', { name: 'Manage' }).click();
  await page.getByRole('combobox', { name: 'Assign checked devices to' }).click();
  await page.getByRole('option', { name: group }).click();
  await page.getByRole('button', { name: 'Apply' }).click();
  await expectNotice(page, `Added 1 device to ${group}.`);
  await expect(row).toContainText(group);

  // The group page: Skip login on, then take the device out.
  await page
    .getByRole('table', { name: 'Groups' })
    .getByRole('row', { name: new RegExp(group) })
    .getByRole('link', { name: 'Manage', exact: true })
    .click();
  await expect(page).toHaveURL(/\/app\/groups\/\d+$/);
  await page.getByRole('button', { name: 'Turn on Skip login' }).click();
  await expectNotice(page, /Skip login turned on/);
  await expect(page.getByRole('button', { name: 'Turn off Skip login' })).toBeVisible();
  await expectNoA11yViolations(page);
  const member = page.getByRole('table', { name: 'Devices in this group' }).getByRole('row', {
    name: new RegExp(mac),
  });
  await member.getByRole('button', { name: 'Remove' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('will need to log in unless');
  await dialog.getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, /from this group/);
  await expect(member).toBeHidden();

  // Back on the list: pause and resume, ignore and un-ignore, delete.
  await page.getByRole('link', { name: /All devices/ }).click();
  await page.getByRole('searchbox', { name: /Search MAC/ }).fill(mac);
  await page.getByRole('button', { name: 'Search' }).click();
  await row.getByRole('button', { name: 'Pause' }).click();
  await expectNotice(page, 'Paused.');
  await expect(row).toContainText('Paused');
  await row.getByRole('button', { name: 'Resume' }).click();
  await expectNotice(page, 'Resumed.');
  await row.getByRole('button', { name: 'Ignore' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Ignore' }).click();
  await expectNotice(page, 'Set 1 device to Ignore.');
  await expect(row.getByRole('button', { name: 'Pause' })).toBeHidden();
  await row.getByRole('button', { name: 'Un-ignore' }).click();
  await expectNotice(page, 'Removed Ignore from 1 device.');
  await row.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Device removed.');
  // The search still names the MAC, so the table now says nothing matches.
  await expect(page.getByRole('row', { name: /No devices match/ })).toBeVisible();
});
