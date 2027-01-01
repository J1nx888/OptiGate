import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

// Each attempt's holiday is for its own kid: two holidays for Everyone on
// one date would clash, and would change every other spec's schedules.
test('holidays: add one for a kid, Today only shows on their page, copy, remove, delete', async ({
  page,
}, testInfo) => {
  const p = runTag(testInfo);
  const name = `E2E holiday ${p}`;
  const kid = `Holiday ${p}`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', {
    username: `e2e-holiday-${p}`,
    display_name: kid,
    password: 'e2e-kid-password',
  });
  const lookups = (await (await page.request.get('/api/v1/lookups/entities')).json()) as {
    users: { id: number; label: string }[];
  };
  const userId = lookups.users.find((u) => u.label === kid)?.id ?? 0;

  await page.goto('rules#holidays'); // unfolds them
  const card = page.locator('.MuiAccordion-root', {
    has: page.getByRole('heading', { name: /^Holidays/ }),
  });
  await card.getByRole('button', { name: 'Add holiday' }).click();
  const add = page.getByRole('form', { name: 'Add a holiday' });
  await add.getByRole('textbox', { name: 'Name' }).fill(name);
  await add.getByRole('button', { name: 'Add' }).click();
  await expectNotice(page, `Added ${name}.`);
  await expect(page).toHaveURL(/\/app\/schedules\/holidays\/\d+$/);
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();

  // For the kid only, then Snow Day today.
  const settings = page.getByRole('form', { name: 'Holiday' });
  await settings.getByRole('checkbox', { name: 'Everyone' }).uncheck();
  await settings.getByRole('combobox', { name: 'Children' }).click();
  await page.getByRole('option', { name: kid }).click();
  await settings.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  await page.getByRole('button', { name: 'Today only' }).click();
  await expectNotice(page, new RegExp(`^${name}: .* added\\.$`));
  const dates = page.getByRole('table', { name: 'Dates' });
  // Not the header row, which a phone's cards don't have.
  const rows = dates.locator('tbody').getByRole('row');
  await expect(rows).toHaveCount(1);
  await expect(dates).toContainText('On today');
  await expect(page.getByText('One of its dates: schedules use their Sunday hours.')).toBeVisible();
  await expectNoA11yViolations(page);

  // The kid's page says so, linked back to the holiday.
  await page.goto(`users/${String(userId)}?tab=schedules`);
  const chip = page.getByRole('link', { name: `${name}: behaving like Sunday` });
  await expect(chip).toBeVisible();
  await expectNoA11yViolations(page);
  await chip.click();
  await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();

  // Copy to next year, then remove this year's.
  const today = rows.first();
  await today.getByRole('button', { name: 'Copy to next year' }).click();
  await expectNotice(page, new RegExp(`^${name}: .* added\\.$`));
  await expect(rows).toHaveCount(2);
  await today.getByRole('button', { name: 'Remove' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Dates removed.');
  await expect(rows).toHaveCount(1);
  await expect(dates).toContainText('Upcoming');

  await page.getByRole('button', { name: 'Delete holiday' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete holiday' }).click();
  await expectNotice(page, `Deleted ${name}.`);
  await expect(page).toHaveURL(/\/app\/rules\?tab=schedules#holidays$/);
  await expect(card.getByRole('row', { name: new RegExp(name) })).toBeHidden();
});
