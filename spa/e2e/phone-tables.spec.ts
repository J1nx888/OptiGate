import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag, seed } from './helpers';

const SMALLEST_PHONE = { width: 360, height: 740 };
const PAGES = [
  'devices',
  'devices?tab=groups',
  'devices?tab=away',
  'integrations',
  'integrations/away-from-home',
  'users',
  'rules?tab=sites',
  'rules?tab=categories',
  'rules?tab=schedules',
  'report',
];

test('on a small phone no page is wider than the screen, its tables included', async ({
  page,
  isMobile,
}, testInfo) => {
  test.skip(!isMobile, 'a wide table may scroll sideways on a computer');
  await page.setViewportSize(SMALLEST_PHONE);
  // Rows of its own, so that no list is empty.
  const tag = runTag(testInfo);
  await seed(page, 'words', tag);
  await seed(page, 'report', tag);
  await apiPost(page, '/categories', { name: `E2E category ${tag}` });
  await apiPost(page, '/groups', { name: `E2E group ${tag}` });
  for (const path of PAGES) {
    await page.goto(path);
    await expect(page.locator('main').locator('table, li').first()).toBeVisible();
    const tooWide = await page.evaluate(() =>
      [document.documentElement, ...document.querySelectorAll('.MuiTableContainer-root')]
        .filter((box) => box.scrollWidth > box.clientWidth)
        .map((box) => box.querySelector('table')?.getAttribute('aria-label') ?? box.className),
    );
    expect(tooWide, path).toEqual([]);
  }
});

/** The Rules page's categories with their tick boxes: two of the test's own,
 *  so that ticking one row leaves another. */
async function rowsToTick(page: Page, tag: string) {
  for (const name of [`E2E tick ${tag}`, `E2E leave ${tag}`]) {
    await apiPost(page, '/categories', { name });
  }
  await page.goto('rules?tab=categories');
  await page.getByRole('button', { name: 'Change several' }).click();
  const rows = page.locator('tbody').getByRole('row');
  await expect(rows.first().getByRole('checkbox')).toBeVisible();
  return rows;
}

test("on a phone a row's tick box is clear of its name", async ({ page, isMobile }, testInfo) => {
  test.skip(!isMobile, 'a computer has a column for the tick boxes');
  const row = (await rowsToTick(page, runTag(testInfo))).first();
  const tick = await row.getByRole('checkbox').locator('..').boundingBox();
  const name = await row.locator('.MuiTypography-root').first().boundingBox();
  expect(tick && name && tick.x + tick.width).toBeLessThanOrEqual(name?.x ?? 0);
});

test('ticked rows pass accessibility checks in light and dark mode', async ({ page }, testInfo) => {
  const rows = await rowsToTick(page, runTag(testInfo));
  await rows.first().getByRole('checkbox').check();
  await expect(page.getByRole('checkbox', { name: 'Select all' })).toBeChecked({
    indeterminate: true,
  });
  await rows.first().hover();
  await expectNoA11yViolations(page);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(15, 23, 42)');
  await expectNoA11yViolations(page);
});
