import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('schedules: two windows, categories survive a lockout save, copy, shift mode, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const name = `E2E sched ${p}`;
  const category = `E2E sched cat ${p}`;
  await page.goto('no-such-page');
  await apiPost(page, '/categories', { name: category, subscription_url: '' });
  await apiPost(page, '/users', {
    username: `e2e-sched-${p}`,
    display_name: `Sched ${p}`,
    password: 'e2e-kid-password',
  });

  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: 'Schedules' })
    .click();
  await expect(page).toHaveURL(/\/app\/schedules$/);

  // Add with two windows: the default 21:00–06:00 on Mon, plus Sat daytime.
  const add = page.getByRole('form', { name: 'Add a schedule' });
  await add.getByRole('textbox', { name: 'Name' }).fill(name);
  await add
    .getByRole('group', { name: 'Time window 1' })
    .getByRole('checkbox', { name: 'Mon' })
    .check();
  await add.getByRole('button', { name: '+ Add another time window' }).click();
  const second = add.getByRole('group', { name: 'Time window 2' });
  await second.getByRole('checkbox', { name: 'Sat' }).check();
  await second.getByLabel('Starts').fill('07:00');
  await second.getByLabel('Ends').fill('21:30');
  await add.getByRole('button', { name: 'Add schedule' }).click();
  await expectNotice(page, `Added ${name}.`);
  const row = page.getByRole('row', { name: new RegExp(name) });
  await expect(row).toContainText('Mon 9:00 PM–6:00 AM');
  await expect(row).toContainText('Sat 7:00 AM–9:30 PM');
  await expectNoA11yViolations(page);

  // Its page: block the category for the kid, then a lockout save.
  await row.getByRole('link', { name: 'Manage' }).click();
  await expect(page).toHaveURL(/\/app\/schedules\/\d+$/);
  await page.getByRole('checkbox', { name: category }).check();
  await page.getByRole('combobox', { name: 'Users' }).click();
  await page.getByRole('option', { name: `Sched ${p}` }).click();
  await page.getByRole('button', { name: 'Save schedule' }).click();
  await expectNotice(page, 'Saved.');
  const lockout = page.getByRole('checkbox', { name: 'Full lockout (no internet at all)' });
  await lockout.check();
  await expect(page.getByRole('checkbox', { name: category })).toBeHidden();
  await page.getByRole('button', { name: 'Save schedule' }).click();
  await expectNotice(page, 'Saved.');
  await page.reload();
  await expect(lockout).toBeChecked();
  await lockout.uncheck();
  await expect(page.getByRole('checkbox', { name: category })).toBeChecked(); // kept
  await expectNoA11yViolations(page);

  // Copy lands on the copy's page; delete the copy from the list.
  await page.getByRole('button', { name: 'Copy this schedule' }).click();
  await expectNotice(page, /^Copied /);
  await expect(page.getByRole('heading', { name: `Copy of ${name}`, level: 1 })).toBeVisible();
  await page.getByRole('link', { name: /All schedules/ }).click();
  const copyRow = page.getByRole('row', { name: new RegExp(`Copy of ${name}`) });
  await copyRow.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Schedule removed.');
  await expect(copyRow).toBeHidden();

  // Shift mode now for the kid, then cancel it.
  const shift = page.locator('.MuiCard-root', {
    has: page.getByRole('heading', { name: 'Shift mode now' }),
  });
  await shift.getByRole('combobox', { name: 'Who' }).click();
  await page.getByRole('option', { name: `Sched ${p} (kid)` }).click();
  await shift.getByRole('combobox', { name: 'Schedule' }).click();
  await page.getByRole('option', { name, exact: true }).click();
  await shift.getByRole('button', { name: 'Shift now' }).click();
  await expectNotice(page, /forced active until/);
  const override = page.getByRole('row', { name: new RegExp(`Sched ${p}`) });
  await expect(override).toContainText(name);
  await override.getByRole('button', { name: 'Cancel' }).click();
  await expectNotice(page, /Override cancelled/);
  await expect(override).toBeHidden();

  await row.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Schedule removed.');
  await expect(row).toBeHidden();
});
