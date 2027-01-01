import { randomBytes } from 'node:crypto';

import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

const randomMac = () =>
  `aa:bb:cc:${randomBytes(3)
    .toString('hex')
    .replace(/(..)(?=.)/g, '$1:')}`;

test('devices: add one, put it in a group, sign-in and members there, pause, not filtered, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const mac = randomMac();
  const group = `E2E group ${p}`;
  const device = `E2E device ${p}`;
  const row = page
    .getByRole('list', { name: 'Devices', exact: true })
    .getByRole('listitem')
    .filter({ hasText: device });
  /** Searched for, so it is on the first page whatever else exists. */
  const findDevice = async () => {
    await page.getByRole('searchbox', { name: 'Name, maker or address' }).fill(mac);
    await page.getByRole('button', { name: 'Search' }).click();
    await expect(row).toBeVisible();
  };
  const withTheTicked = async (action: string) => {
    await page.getByRole('checkbox', { name: `Select ${device}` }).check();
    await page.getByRole('toolbar').getByRole('button', { name: action }).click();
  };
  const answer = (label: string) =>
    page.getByRole('dialog').getByRole('button', { name: label }).click();

  await page.goto('no-such-page');
  await (await openMenu(page, isMobile)).getByRole('link', { name: 'Devices' }).click();
  await expect(page).toHaveURL(/\/app\/devices$/);

  await page.getByRole('tab', { name: 'Groups' }).click();
  await page.getByRole('button', { name: 'Add a group' }).click();
  const addGroup = page.getByRole('form', { name: 'Add a group' });
  await addGroup.getByRole('textbox', { name: 'Group name' }).fill(group);
  await addGroup.getByRole('button', { name: 'Add a group' }).click();
  await expect(addGroup).toBeHidden();
  await expectNotice(page, `Added group ${group}.`);
  await page.getByRole('tab', { name: 'All devices' }).click();

  await page.getByRole('button', { name: 'Add a device' }).click();
  const add = page.getByRole('form', { name: 'Add a device' });
  await add.getByRole('textbox', { name: 'MAC address' }).fill(mac.toUpperCase());
  await add.getByRole('textbox', { name: 'Name' }).fill(device);
  await add.getByRole('button', { name: 'Add device' }).click();
  await expectNotice(page, `Added ${mac}.`);
  await findDevice();
  await expect(row).toContainText("No one's. Never seen.");
  await expectNoA11yViolations(page);

  await page.getByRole('button', { name: 'Select several' }).click();
  await withTheTicked('Put in a group');
  await page.getByRole('combobox', { name: 'Group' }).click();
  await page.getByRole('option', { name: group }).click();
  await page.getByRole('button', { name: 'Put in the group' }).click();
  await expectNotice(page, `Added 1 device to ${group}.`);
  await expect(row).toContainText(group);
  await expectNoA11yViolations(page);

  // The group's page: its devices skip the sign-in, then this one leaves it.
  await page.getByRole('tab', { name: 'Groups' }).click();
  await expectNoA11yViolations(page);
  await page.getByRole('link', { name: `Open ${group}` }).click();
  await expect(page).toHaveURL(/\/app\/groups\/\d+$/);
  await page.getByRole('button', { name: 'Change: Signing in' }).click();
  const noSignIn = page.getByRole('switch', { name: 'Go online without signing in' });
  await noSignIn.click();
  await expectNotice(page, /go online without/);
  await expect(page.getByText('They go online without signing in')).toBeVisible();
  await expect(noSignIn).toBeChecked();
  await expectNoA11yViolations(page);
  const member = page
    .getByRole('list', { name: 'Devices in this group' })
    .getByRole('listitem')
    .filter({ hasText: device });
  await member.getByRole('button', { name: `Remove ${device}` }).click();
  await expect(page.getByRole('dialog')).toContainText('has to sign in unless it already did');
  await answer('Remove');
  await expectNotice(page, /from this group/);
  await expect(member).toBeHidden();
  await page.getByRole('button', { name: 'Delete this group' }).click();
  await answer('Delete');
  await expect(page).toHaveURL(/\/app\/devices\?tab=groups$/);
  await expectNotice(page, 'Group removed.');
  await expect(page.getByRole('link', { name: `Open ${group}` })).toBeHidden();

  // Back on the list: pause and resume, not filtered and filtered, delete.
  await page.getByRole('tab', { name: 'All devices' }).click();
  await findDevice();
  await row.getByRole('button', { name: 'Pause' }).click();
  await expectNotice(page, 'Paused.');
  await expect(row).toContainText('Paused');
  await row.getByRole('button', { name: 'Resume' }).click();
  await expectNotice(page, 'Resumed.');
  await page.getByRole('button', { name: 'Select several' }).click();
  await withTheTicked("Don't filter");
  await answer("Don't filter");
  await expectNotice(page, 'OptiGate no longer filters 1 device.');
  await expect(row).toContainText('Not filtered');
  await expect(row.getByRole('button', { name: 'Pause' })).toBeHidden();
  await withTheTicked('Filter again');
  await expectNotice(page, 'OptiGate filters 1 device again.');

  // Its own page: a new name, not filtered and filtered, delete.
  await row.getByRole('link', { name: `Open ${device}` }).click();
  await expect(page.getByRole('heading', { name: device, level: 1 })).toBeVisible();
  await page.getByRole('button', { name: 'Network details' }).click();
  await expect(page.getByRole('table', { name: 'Device details' })).toContainText(mac);
  await page.getByRole('button', { name: 'Change: Name' }).click();
  await page.getByRole('textbox', { name: 'Name' }).fill(`${device} renamed`);
  await page.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  await expect(page.getByRole('heading', { name: `${device} renamed`, level: 1 })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('button', { name: 'Change: Filtering' }).click();
  await page.getByRole('button', { name: "Don't filter it" }).click();
  await answer("Don't filter it");
  await expectNotice(page, 'Saved.');
  await expect(page.getByText("OptiGate doesn't filter it")).toBeVisible();
  await expect(page.getByRole('button', { name: /^Pause/ })).toBeHidden();
  await expectNoA11yViolations(page);
  await page.getByRole('button', { name: 'Filter it again' }).click();
  await expectNotice(page, 'Saved.');
  await expect(page.getByRole('button', { name: `Pause ${device} renamed` })).toBeVisible();
  await page.getByRole('button', { name: 'Delete this device' }).click();
  await answer('Delete');
  await expect(page).toHaveURL(/\/app\/devices$/);
  await expectNotice(page, 'Device removed.');
  await page.getByRole('searchbox', { name: 'Name, maker or address' }).fill(mac);
  await page.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByText('No device matches.')).toBeVisible();
});

test('a paused device whose child is deleted is called out, still paused, until it has an owner', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Left kid ${tag}`;
  const device = `Left tablet ${tag}`;

  await page.goto('users');
  await page.getByRole('button', { name: 'Add a child' }).click();
  const addChild = page.getByRole('form', { name: 'Add a child' });
  await addChild.getByLabel('Name', { exact: true }).fill(kid);
  await addChild.getByLabel('Sign-in name').fill(`left-${tag}`);
  await addChild.getByLabel('Password').fill('e2e-kid-password');
  await addChild.getByRole('button', { name: 'Add', exact: true }).click();
  await expectNotice(page, `Added ${kid}.`);

  await page.goto('devices');
  await page.getByRole('button', { name: 'Add a device' }).click();
  const add = page.getByRole('form', { name: 'Add a device' });
  await add.getByRole('textbox', { name: 'MAC address' }).fill(randomMac());
  await add.getByRole('textbox', { name: 'Name' }).fill(device);
  await add.getByRole('combobox', { name: 'Whose is it?' }).click();
  await page.getByRole('option', { name: kid }).click();
  await add.getByRole('button', { name: 'Add device' }).click();
  await expect(add).toBeHidden();

  // Their only device, paused by itself; then the child is deleted.
  await page.getByRole('searchbox', { name: 'Name, maker or address' }).fill(device);
  await page.getByRole('button', { name: 'Search' }).click();
  await page.getByRole('button', { name: `Pause ${device}` }).click();
  await expectNotice(page, 'Paused.');
  await page.goto('users');
  await page.getByRole('link', { name: `Open ${kid}`, exact: true }).click();
  await page.getByRole('tab', { name: 'Account' }).click();
  await page.getByRole('button', { name: 'Delete this child' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(
    page,
    `The child is deleted. No owner now: ${device}. Still paused: ${device}.`,
  );

  await page.goto('home');
  await expect(page.getByText(`${device} (paused)`)).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('link', { name: 'Choose an owner' }).click();
  const left = page
    .getByRole('list', { name: 'No owner' })
    .getByRole('listitem')
    .filter({ hasText: device });
  await expect(left).toContainText('is still paused');
  await expectNoA11yViolations(page);

  await left.getByRole('button', { name: `Resume ${device}` }).click();
  await expect(left).toContainText('only the rules for everyone apply');
  await left.getByRole('combobox', { name: 'Whose is it?' }).click();
  await page.getByRole('option', { name: 'The whole house' }).click();
  await left.getByRole('button', { name: `Save whose ${device} is` }).click();
  await expect(left).toBeHidden();
});
