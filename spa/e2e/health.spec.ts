import { expect, test } from '@playwright/test';

import { expectNoA11yViolations } from './helpers';

test('Health: overview tiles link to the detail pages; all pass accessibility checks', async ({
  page,
  isMobile,
}) => {
  await page.goto('no-such-page');
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await nav.getByRole('button', { name: 'Health' }).click();
  await nav.getByRole('link', { name: 'Overview' }).click();
  await expect(page).toHaveURL(/\/app\/health\/overview$/);

  // The e2e backend runs without the interception profile or host services.
  const filtering = page.getByRole('region', { name: 'Filtering', exact: true });
  await expect(filtering).toContainText("Filtering isn't running");
  await expect(page.getByRole('alert').first()).toContainText(
    /worth a look|needs fixing|need fixing/,
  );
  await expectNoA11yViolations(page);

  // The banner names it as a link too.
  await expect(
    page.getByRole('alert').first().getByRole('link', { name: 'Filtering', exact: true }),
  ).toBeVisible();
  await filtering.getByRole('link', { name: 'See details' }).click();
  await expect(page).toHaveURL(/\/app\/health\/interception#interception$/);
  // The card explains it.
  await expect(
    page.getByRole('region', { name: 'Filtering', exact: true }).getByRole('alert'),
  ).toContainText("Filtering isn't running");
  await expect(page.getByRole('heading', { name: 'Interception layer' })).toBeVisible();
  await expect(page.getByText(/Not running\./)).toBeVisible();
  await expect(page.getByRole('heading', { name: /Report log/ })).toBeVisible();
  await expectNoA11yViolations(page);

  await page.goto('health/host');
  await expect(page.getByRole('heading', { name: /Diagnostic poller/ })).toBeVisible();
  await expect(page.getByText('Updates on its own every 15 seconds.')).toBeVisible();
  await expectNoA11yViolations(page);

  // The classic Health page's address opens the new one, on Overview.
  await page.goto('/health');
  await expect(page).toHaveURL(/\/app\/health\/overview$/);
  await page.goto('health');
  await expect(page).toHaveURL(/\/app\/health\/overview$/);
});
