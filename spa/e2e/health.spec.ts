import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu } from './helpers';

/** A part's row, by the button that opens it. */
function part(page: Page, button: string) {
  const open = page.getByRole('button', { name: button, exact: true });
  return { open, row: page.getByRole('listitem').filter({ has: open }) };
}

test('Health: what needs a look opens in place, and the parts that work are folded', async ({
  page,
  isMobile,
}) => {
  await page.goto('no-such-page');
  const nav = await openMenu(page, isMobile);
  await nav.getByRole('link', { name: 'System' }).click();
  await expect(page).toHaveURL(/\/app\/system$/);

  // The e2e backend runs without the interception profile or host services.
  await expect(page.getByRole('heading', { name: /worth a look|need(s)? fixing/ })).toBeVisible();
  const filtering = part(page, 'What to do: Filtering');
  await expect(filtering.row).toContainText("Filtering isn't running");
  await expectNoA11yViolations(page);

  await filtering.open.click();
  await expect(page).toHaveURL(/\/app\/system$/);
  await expect(filtering.row.getByText(/^Devices go straight to the router/)).toBeVisible();
  await expect(filtering.row.getByRole('heading', { name: 'Interception layer' })).toBeHidden();
  await expectNoA11yViolations(page);
  await filtering.row.getByRole('button', { name: 'Technical details' }).click();
  await expect(
    filtering.row.getByRole('heading', { name: 'Interception layer', level: 3 }),
  ).toBeVisible();
  await expect(filtering.row.getByText(/Not running\./)).toBeVisible();
  await expectNoA11yViolations(page);

  // Nothing to turn off while filtering itself doesn't run.
  await expect(page.getByRole('heading', { name: 'Filtering for the whole house' })).toBeHidden();
  await expect(page.getByText('Updates on its own every 15 seconds.')).toBeVisible();
});

test('Health: old links open the part they name', async ({ page }) => {
  await page.goto('health/host#poller');
  await expect(page).toHaveURL(/\/app\/system\?tab=health#poller$/);
  const poller = part(page, 'See details: Diagnostics collector');
  await expect(poller.open).toHaveAttribute('aria-expanded', 'true');
  await expect(poller.row.getByRole('heading', { name: /Diagnostic poller/ })).toBeVisible();
  await expect(poller.open).toBeInViewport();
  await expectNoA11yViolations(page);

  // The classic page's address, and the ones from before the System page.
  for (const address of ['/health', 'health', 'health/overview', 'health/interception']) {
    await page.goto(address);
    await expect(page).toHaveURL(/\/app\/system\?tab=health$/);
  }
});
