import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, runTag } from './helpers';

/** The toast an action shows, then closed: toasts queue one at a time, and
 *  axe must not sample one mid-fade (its colours are blended then). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('create a user, manage them, approve and remove a show, then delete them', async ({
  page,
  isMobile,
}, testInfo) => {
  // One user per attempt (desktop and phone share the backend).
  const tag = runTag(testInfo);
  const username = `e2e-${tag}`;

  // Reached through the sidebar, it stays in the SPA (Users is migrated).
  await page.goto('no-such-page');
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: 'Users' })
    .click();
  await expect(page).toHaveURL(/\/app\/users$/);

  const form = page.getByRole('form', { name: 'Add user' });
  await form.getByLabel('Username').fill(username);
  await form.getByLabel('Display name').fill(`E2E ${tag}`);
  await form.getByLabel('Password').fill('e2e-kid-password');
  await form.getByRole('button', { name: 'Add user' }).click();
  await expectNotice(page, `Added user ${username}.`);

  const row = page.getByRole('row', { name: new RegExp(username) });
  await expect(row).toBeVisible();
  await expect(row).toContainText('0 approved');
  await expectNoA11yViolations(page);

  await row.getByRole('link', { name: 'Manage' }).click();
  await expect(page).toHaveURL(/\/app\/users\/\d+$/);
  await expect(page.getByRole('heading', { level: 1 })).toContainText(`(${username})`);

  const password = page.getByRole('form', { name: 'Change password' });
  await password.getByLabel('New password').fill('another-kid-password');
  await password.getByRole('button', { name: 'Update password' }).click();
  await expectNotice(page, 'Password updated.');

  // A name is given, so no Crunchyroll lookup runs (the e2e backend may or
  // may not have network access).
  const shows = page.getByRole('form', { name: 'Approve show' });
  await shows
    .getByLabel('Paste a new Crunchyroll series URL')
    .fill('https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney');
  await shows.getByLabel('Name (auto-filled, editable)').fill('E2E Show');
  await shows.getByRole('button', { name: 'Approve show' }).click();
  await expectNotice(page, 'Approved E2E Show.');
  const showRow = page.getByRole('row', { name: /GYE5K0XVR/ });
  await expect(showRow).toContainText('E2E Show');
  await expectNoA11yViolations(page);

  await showRow.getByRole('button', { name: 'Remove' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Removed.');
  await expect(showRow).toBeHidden();

  // Back to the list, check only this run's user, bulk delete.
  await page.getByRole('link', { name: /All users/ }).click();
  await expect(page).toHaveURL(/\/app\/users$/);
  await row.getByRole('checkbox').check();
  await page.getByRole('toolbar').getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Deleted 1 user.');
  await expect(row).toBeHidden();

  // The classic Users page's address opens the new one.
  await page.goto('/users');
  await expect(page).toHaveURL(/\/app\/users$/);
});
