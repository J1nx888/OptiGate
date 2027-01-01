import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu, runTag } from './helpers';

/** The toast an action shows, then closed: toasts queue one at a time, and
 *  axe must not sample one mid-fade (its colours are blended then). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('add a child, pause them, approve and remove a show, then delete the child', async ({
  page,
  isMobile,
}, testInfo) => {
  // One child per attempt (desktop and phone share the backend).
  const tag = runTag(testInfo);
  const username = `e2e-${tag}`;
  const kid = `E2E ${tag}`;

  await page.goto('no-such-page');
  const menu = await openMenu(page, isMobile);
  await menu.getByRole('link', { name: 'Children' }).click();
  await expect(page).toHaveURL(/\/app\/users$/);

  const form = page.getByRole('form', { name: 'Add a child' });
  await page.getByRole('button', { name: 'Add a child' }).click();
  await form.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(form.getByText('Type a name first')).toBeVisible();
  await expectNoA11yViolations(page);
  await form.getByLabel('Name', { exact: true }).fill(kid);
  await form.getByLabel('Sign-in name').fill(username);
  await form.getByLabel('Password').fill('e2e-kid-password');
  await form.getByRole('button', { name: 'Add', exact: true }).click();
  await expectNotice(page, `Added ${kid}.`);
  await expect(form).toBeHidden();

  const row = page
    .getByRole('list', { name: 'Children' })
    .getByRole('listitem')
    .filter({ hasText: kid });
  await expect(row).toContainText('No devices yet');
  await page.getByRole('button', { name: 'More', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Download the certificate' })).toBeVisible();
  await expectNoA11yViolations(page);

  await row.getByRole('button', { name: `Pause ${kid}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Pause' }).click();
  await expectNotice(page, 'Paused the internet for 0 devices.');
  await expect(row).toContainText('Internet paused since');
  await expect(row.getByText('Paused', { exact: true })).toBeVisible();
  await expectNoA11yViolations(page);
  await row.getByRole('button', { name: `Resume ${kid}` }).click();
  await expectNotice(page, 'Resumed 0 devices.');
  await expect(row.getByText('Paused', { exact: true })).toBeHidden();

  await row.getByRole('link', { name: `Open ${kid}` }).click();
  await expect(page).toHaveURL(/\/app\/users\/\d+$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(kid);

  await page.getByRole('tab', { name: 'Account' }).click();
  await expect(page.getByText(username, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Change password' }).click();
  const password = page.getByRole('form', { name: 'Change password' });
  await password.getByLabel('New password').fill('another-kid-password');
  await password.getByRole('button', { name: 'Update password' }).click();
  await expectNotice(page, 'Password updated.');

  // A name is given, so no Crunchyroll lookup runs (the e2e backend may or
  // may not have network access).
  await page.getByRole('tab', { name: 'Sites and shows' }).click();
  await page.getByRole('button', { name: 'Change: Crunchyroll' }).click();
  const shows = page.getByRole('form', { name: 'Approve show' });
  await shows
    .getByLabel('Paste a Crunchyroll link')
    .fill('https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney');
  await shows.getByLabel('Name (filled in from the link)').fill('E2E Show');
  await shows.getByRole('button', { name: 'Approve show' }).click();
  await expectNotice(page, 'Approved E2E Show.');
  const showRow = page.getByRole('row', { name: /GYE5K0XVR/ });
  await expect(showRow).toContainText('E2E Show');
  await expectNoA11yViolations(page);

  await showRow.getByRole('button', { name: 'Remove' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Removed.');
  await expect(showRow).toBeHidden();

  await page.getByRole('tab', { name: 'Account' }).click();
  await page.getByRole('button', { name: 'Delete this child' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'The child is deleted.');
  await expect(page).toHaveURL(/\/app\/users$/);
  await expect(row).toBeHidden();

  // The classic page's address opens the new one.
  await page.goto('/users');
  await expect(page).toHaveURL(/\/app\/users$/);
});
