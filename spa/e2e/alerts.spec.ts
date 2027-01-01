import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu, runTag, seed } from './helpers';

// Rows come from dashboard/e2e_server.py's seed_words(): one alert of
// self-harm, and three of texts with Riley.
test("alerts: one child's, related ones as one, opened and marked", async ({
  page,
  isMobile,
}, testInfo) => {
  const tag = runTag(testInfo);
  await page.goto('no-such-page');
  await seed(page, 'words', tag);

  const menu = await openMenu(page, isMobile);
  await menu.getByRole('button', { name: 'Activity' }).click();
  await menu.getByRole('link', { name: 'Alerts' }).click();
  await expect(page).toHaveURL(/\/app\/alerts$/);
  await expect(page).toHaveTitle('Alerts · OptiGate');

  if (isMobile) {
    const activity = page
      .getByRole('navigation', { name: 'Quick navigation' })
      .getByRole('link', { name: 'Activity' });
    await expect(activity).toHaveAttribute('aria-current', 'true');
  }

  await page.getByRole('combobox', { name: 'Child' }).click();
  await page.getByRole('option', { name: `Words kid ${tag}`, exact: true }).click();
  await expect(page).toHaveURL(/child=\d+/);

  // Self-harm first, the texts as one, and nothing of what they say.
  const texts = 'Possible bullying, 3 alerts with Riley';
  await expect(page.getByRole('heading', { level: 2 })).toHaveText([
    'Possible self-harm, in a picture',
    texts,
  ]);
  await expect(page.getByText('Look at this first')).toBeVisible();
  await expect(page.getByText(/made-up|should not be here/)).toHaveCount(0);
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('alerts.png'), fullPage: true });

  // One is open at a time, each by its own button.
  const group = page.getByRole('main').getByRole('listitem').filter({ hasText: texts });
  await group.getByRole('button', { name: 'Open' }).click();
  const opened = group.getByRole('region', { name: texts });
  await expect(opened.getByText(/^made-up text \d$/)).toHaveCount(1);
  const times = opened.getByRole('group', { name: 'The alerts in this group' });
  await expect(times.getByRole('button')).toHaveCount(3);
  const first = await opened.getByText(/^made-up text \d$/).textContent();
  await times.getByRole('button').nth(1).click();
  await expect(times.getByRole('button').nth(1)).toHaveAttribute('aria-pressed', 'true');
  await expect(opened.getByText(first ?? '', { exact: true })).toHaveCount(0);
  await expect(opened.getByRole('heading', { name: 'What you could do' })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(15, 23, 42)');
  await expectNoA11yViolations(page);
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(243, 245, 250)');
  await page.screenshot({ path: testInfo.outputPath('opened.png'), fullPage: true });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);

  // A mark covers all three, and moves them to the handled ones.
  await opened.getByRole('button', { name: 'We talked about it' }).click();
  await expect(page.getByRole('heading', { name: texts })).toHaveCount(0);
  await page.getByRole('combobox', { name: 'Alerts' }).click();
  await page.getByRole('option', { name: 'Handled' }).click();
  await expect(page.getByRole('heading', { name: texts })).toBeVisible();
  await expect(page.getByText('Talked about it', { exact: true })).toBeVisible();

  await page.goto('events');
  await expect(
    page.getByText(new RegExp(`safety alert \\d+ of E2E phone ${tag}`)).first(),
  ).toBeVisible();
});
