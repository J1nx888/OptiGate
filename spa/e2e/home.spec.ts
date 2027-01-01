import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, runTag, seed } from './helpers';

test('home: a child, and what waits for a parent, answered in one place', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Home kid ${tag}`;
  await page.goto('no-such-page');
  await seed(page, 'home', tag);

  await page.goto('home');
  await expect(page).toHaveTitle('Home · OptiGate');

  // The child's card: today's phone time, and more of it.
  const usage = page.getByRole('progressbar', { name: `${kid}'s phone time used today` });
  await expect(usage).toHaveAttribute('aria-valuenow', '75');
  await page.getByRole('button', { name: `More time for ${kid}`, exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Add 15 min' }).click();
  await expect(usage).toHaveAttribute('aria-valuenow', '60');

  // The alert is counted, never quoted.
  await expect(
    page.getByRole('link', { name: `Review the alerts on E2E phone ${tag}` }),
  ).toBeVisible();
  await expect(page.getByText('made-up.png')).toHaveCount(0);
  await expect(
    page.getByRole('link', { name: `Review the alerts on E2E phone ${tag}` }),
  ).toHaveAttribute('href', /\/alerts\?child=\d+$/);

  await expectNoA11yViolations(page);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expectNoA11yViolations(page);

  // Apps, ticked together.
  await page.getByRole('checkbox', { name: `Game ${tag}` }).check();
  await page.getByRole('checkbox', { name: `Chat ${tag}` }).check();
  await page.getByRole('button', { name: 'Approve', exact: true }).click();
  await expect(page.getByRole('checkbox', { name: `Game ${tag}` })).toHaveCount(0);

  // A request for time, and one for a site.
  await page.getByRole('button', { name: `No more time for ${kid}` }).click();
  await expect(page.getByText(`${kid} asks for more time`)).toHaveCount(0);
  await page.getByRole('button', { name: `No to asked.${tag}.e2e.example` }).click();
  await expect(page.getByText(`${kid} asks for asked.${tag}.e2e.example`)).toHaveCount(0);

  // Pause and resume.
  await page.getByRole('button', { name: `Pause ${kid}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Pause' }).click();
  await page.getByRole('button', { name: `Resume ${kid}` }).click();
  await expect(page.getByRole('button', { name: `Pause ${kid}` })).toBeVisible();

  // Nothing is wider than the screen.
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true);

  // The search goes straight to the child.
  await page.getByRole('combobox', { name: /^Find a child/ }).fill(kid);
  await page.getByRole('option', { name: kid }).click();
  await expect(page).toHaveURL(/\/app\/users\/\d+$/);
});

test('home: an alert outlives its child, and opens in a tab from before an update', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Home kid ${tag}`;
  await page.goto('no-such-page');
  await seed(page, 'home', tag);

  await page.goto('users');
  await page.getByRole('link', { name: `Open ${kid}`, exact: true }).click();
  await page.getByRole('button', { name: `More for ${kid}` }).click();
  await expectNoA11yViolations(page);
  await page.getByRole('menuitem', { name: 'Delete this child' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page).toHaveURL(/\/users$/);
  await page.goto('home');

  // An update takes away the page files this tab knows; the new version has its own.
  let asked = 0;
  await page.route('**/assets/AlertsPage-*.js', async (route) => {
    asked += 1;
    if (asked === 1) await route.fulfill({ status: 404 });
    else await route.continue();
  });
  await page.getByRole('link', { name: `Review the alerts on E2E phone ${tag}` }).click();

  const alert = page.getByRole('listitem').filter({ hasText: `E2E phone ${tag}` });
  await alert.getByRole('button', { name: 'Open' }).click();
  await expect(alert.getByRole('region')).toContainText('made-up.png');
  expect(asked).toBeGreaterThan(1);
});

test('a page whose files stay missing says so instead of reloading forever', async ({ page }) => {
  await page.goto('home');
  await page.route('**/assets/AlertsPage-*.js', (route) => route.fulfill({ status: 404 }));

  await page.goto('alerts');

  await expect(page.getByRole('heading', { name: "This page couldn't be shown" })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reload' })).toBeVisible();
});
