import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, openMenu, runTag } from './helpers';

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

  const menu = await openMenu(page, isMobile);
  await menu.getByRole('link', { name: 'Rules' }).click();
  await expect(page).toHaveURL(/\/app\/rules$/);
  await expect(page.getByRole('tab', { name: 'Schedules', selected: true })).toBeVisible();

  // Add with two windows: the default 21:00–06:00 on Mon, plus Sat daytime.
  const add = page.getByRole('form', { name: 'Add a schedule' });
  await page.getByRole('button', { name: 'Add a schedule' }).click();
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
  const row = page.getByRole('row', { name: new RegExp(`^${name}`) });
  await expect(row).toContainText('Mon, 9:00 PM to 6:00 AM');
  await expect(row).toContainText('Sat, 7:00 AM to 9:30 PM');
  await expectNoA11yViolations(page);

  // Its page: block the category for the kid, then a lockout save.
  await row.getByRole('link', { name: `Open ${name}` }).click();
  await expect(page).toHaveURL(/\/app\/schedules\/\d+$/);
  await page.getByRole('checkbox', { name: category }).check();
  await page.getByRole('combobox', { name: 'Children' }).click();
  await page.getByRole('option', { name: `Sched ${p}` }).click();
  await page.getByRole('button', { name: 'Save schedule' }).click();
  await expectNotice(page, 'Saved.');
  const lockout = page.getByRole('checkbox', { name: 'No internet at all' });
  await lockout.check();
  await expect(page.getByRole('checkbox', { name: category })).toBeHidden();
  await page.getByRole('button', { name: 'Save schedule' }).click();
  await expectNotice(page, 'Saved.');
  await page.reload();
  await expect(lockout).toBeChecked();
  await lockout.uncheck();
  await expect(page.getByRole('checkbox', { name: category })).toBeChecked(); // kept
  await expectNoA11yViolations(page);

  // Copy lands on the copy's page; delete the copy there.
  await page.getByRole('button', { name: 'Copy this schedule' }).click();
  await expectNotice(page, /^Copied /);
  await expect(page.getByRole('heading', { name: `Copy of ${name}`, level: 1 })).toBeVisible();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Schedule removed.');
  await expect(page).toHaveURL(/\/app\/rules\?tab=schedules$/);
  await expect(row).toBeVisible();
  await expect(page.getByRole('row', { name: new RegExp(`Copy of ${name}`) })).toBeHidden();

  // A different schedule for the child for now, then back again.
  await page.getByRole('button', { name: /^Use a different schedule for now/ }).click();
  const shift = page.locator('.MuiAccordion-root', {
    has: page.getByRole('heading', { name: /^Use a different schedule for now/ }),
  });
  await shift.getByRole('combobox', { name: 'Who' }).click();
  await page.getByRole('option', { name: `Sched ${p} (kid)` }).click();
  await shift.getByRole('combobox', { name: 'Schedule' }).click();
  await page.getByRole('option', { name, exact: true }).click();
  // The pick shows, and the clock says when it ends.
  await shift.getByRole('button', { name: '4h' }).click();
  await expect(shift.getByRole('button', { name: '4h' })).toHaveAttribute('aria-pressed', 'true');
  await expect(shift.getByLabel('Or until')).toHaveValue(/^\d\d:\d\d$/);
  await shift.getByRole('button', { name: 'Use it now' }).click();
  await expectNotice(page, `${name} is on until`);
  const override = page
    .getByRole('table', { name: 'On a different schedule for now' })
    .getByRole('row', { name: new RegExp(`Sched ${p}`) });
  await expect(override).toContainText(name);
  await override.getByRole('button', { name: 'Stop' }).click();
  await expectNotice(page, /The usual schedules are back/);
  await expect(override).toBeHidden();

  await row.getByRole('link', { name: `Open ${name}` }).click();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Schedule removed.');
  await expect(row).toBeHidden();
});
