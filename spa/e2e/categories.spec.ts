import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, openMenu, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

/** No subscription URLs here: nothing in e2e may reach the network. */
test('categories: manual category, add domains, search, remove, block for a kid, add to a schedule, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const name = `E2E cat ${p}`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', {
    username: `e2e-cat-${p}`,
    display_name: `Cat ${p}`,
    password: 'e2e-kid-password',
  });

  const menu = await openMenu(page, isMobile);
  await menu.getByRole('link', { name: 'Rules' }).click();
  await page.getByRole('tab', { name: 'Categories' }).click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=categories$/);

  const add = page.getByRole('form', { name: 'Add a category' });
  await page.getByRole('button', { name: 'Add a category' }).click();
  await add.getByRole('textbox', { name: 'Name' }).fill(name);
  await add.getByRole('button', { name: 'Add category' }).click();
  await expectNotice(page, `Added ${name}.`);
  const row = page.getByRole('row', { name: new RegExp(name) });
  await expect(row).toContainText('Not blocked yet');
  await expectNoA11yViolations(page);

  // Its page: one domain, then a pasted list.
  await row.getByRole('link', { name: `Open ${name}` }).click();
  await expect(page).toHaveURL(/\/app\/categories\/\d+$/);
  await expect(page.getByRole('heading', { name })).toBeVisible();
  const one = page.getByRole('form', { name: 'Add domain' });
  await one.getByRole('textbox', { name: 'Pattern' }).fill(`casino-${p}.example`);
  await one.getByRole('button', { name: 'Add domain' }).click();
  await expectNotice(page, 'Domain added.');
  await page.getByRole('button', { name: 'Add many domains at once' }).click();
  const bulk = page.getByRole('form', { name: 'Add many domains at once' });
  await bulk
    .getByRole('textbox', { name: 'Domains, one per line' })
    .fill(`www.poker-${p}.example\nhttps://bets-${p}.example/page\nposter-${p}.example`);
  await bulk.getByRole('button', { name: 'Add pasted domains' }).click();
  await expectNotice(page, 'Added 3 domains.');
  await expect(page.getByRole('heading', { name: 'Domains (4)' })).toBeVisible();
  await expectNoA11yViolations(page);

  // Search, then remove one of the matches.
  await page.getByRole('searchbox', { name: 'Search domains…' }).fill('po');
  await page.getByRole('button', { name: 'Search' }).click();
  await expect(page.getByRole('heading', { name: 'Domains (2 of 4)' })).toBeVisible();
  const poker = page.getByRole('row', { name: new RegExp(`poker-${p}`) });
  await expect(poker).toContainText('manual');
  await poker.getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Domain removed.');
  await expect(page.getByRole('heading', { name: 'Domains (1 of 3)' })).toBeVisible();

  // Block it for the kid.
  const blocked = page.getByRole('form', { name: 'Blocked for' });
  await blocked.getByRole('combobox', { name: 'Children' }).click();
  await page.getByRole('option', { name: `Cat ${p}` }).click();
  await blocked.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Access updated.');

  // Its Schedules card (internal #256): add it to a schedule from here, see it on
  // the schedule's page, then take it out again.
  const schedule = `E2E cat sched ${p}`;
  const created = (await apiPost(page, '/schedules', {
    name: schedule,
    windows: [{ days: ['sat'], start_time: '07:00', end_time: '09:00' }],
    time_zone: 'UTC',
    lockout_all: false,
    is_fallback: false,
  })) as { id: number };
  await page.reload();
  const card = page.getByRole('form', { name: 'Add to schedule' });
  await card.getByRole('combobox', { name: 'Add to a schedule' }).click();
  await page.getByRole('option', { name: schedule }).click();
  await card.getByRole('button', { name: 'Add to schedule' }).click();
  await expectNotice(page, `${name} is now blocked while ${schedule} is on.`);
  const scheduleRow = page
    .getByRole('table', { name: 'Schedules this category is blocked during' })
    .getByRole('row', { name: new RegExp(schedule) });
  await expect(scheduleRow).toContainText('Sat 7:00 AM–9:00 AM');
  await expectNoA11yViolations(page);
  await scheduleRow.getByRole('link', { name: schedule }).click();
  await expect(page).toHaveURL(new RegExp(`/app/schedules/${String(created.id)}\\?from=category:`));
  await expect(page.getByRole('checkbox', { name })).toBeChecked();
  await page.goBack();
  await scheduleRow.getByRole('button', { name: `Remove from ${schedule}` }).click();
  await expectNotice(page, `${name} is no longer blocked by ${schedule}.`);
  await expect(scheduleRow).toBeHidden();

  // The lookup finds it from the list page, then delete the category.
  await page.getByRole('link', { name: /All categories/ }).click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=categories$/);
  await expect(row).toContainText('Always blocked');
  await expect(row).toContainText(`Cat ${p}`);
  await page.getByRole('button', { name: /^Find a site in the categories/ }).click();
  const lookup = page.getByRole('search', { name: 'Find a site in the categories' });
  await lookup.getByRole('textbox', { name: 'Site' }).fill(`www.casino-${p}.example`);
  await lookup.getByRole('button', { name: 'Search' }).click();
  await expect(page).toHaveURL(/domain=www\.casino/);
  await expect(page.getByRole('list', { name: /Categories listing/ })).toContainText(name);
  await row.getByRole('link', { name: `Open ${name}` }).click();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Category removed.');
  await expect(page).toHaveURL(/\/app\/rules\?tab=categories$/);
  await expect(row).toBeHidden();
});
