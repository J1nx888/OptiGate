import { expect, request, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu, runTag } from './helpers';

test('a failed login shows up among the events of System', async ({
  page,
  baseURL,
  isMobile,
}, testInfo) => {
  // Seed a real event: one failed login from a separate, anonymous context.
  // The sign-in limits are then told to forget it, so repeated runs never
  // lock a later sign-in out.
  const origin = (baseURL ?? '').replace(/app\/$/, '');
  const anonymous = await request.newContext({ baseURL: origin });
  const marker = `e2e-events-${runTag(testInfo)}`;
  await anonymous.post('/api/v1/auth/login', { data: { username: marker, password: 'wrong' } });
  expect((await anonymous.post('/e2e-only/forget-failed-logins')).ok()).toBe(true);
  await anonymous.dispose();

  // A tab of System, which the menu opens.
  await page.goto('no-such-page');
  const nav = await openMenu(page, isMobile);
  await nav.getByRole('link', { name: 'System' }).click();
  await expect(page).toHaveTitle('System · OptiGate');
  await page.getByRole('tab', { name: 'Events' }).click();
  await expect(page).toHaveURL(/\/app\/system\?tab=events$/);

  const row = page.getByRole('listitem').filter({ hasText: marker });
  await expect(row).toBeVisible();
  await expect(row).toContainText('Dashboard sign-in');
  await expect(row).toContainText('Problem');

  await page.getByRole('combobox', { name: 'Show' }).click();
  await page.getByRole('option', { name: 'Changes' }).click();
  await expect(row).toBeHidden();
  await page.getByRole('combobox', { name: 'Show' }).click();
  await page.getByRole('option', { name: 'Problems' }).click();
  await expect(row).toBeVisible();

  const search = page.getByRole('searchbox', { name: 'Search events…' });
  await search.fill('nothing-matches-this');
  await expect(row).toBeHidden();
  await search.fill(marker);
  await expect(row).toBeVisible();
  await expectNoA11yViolations(page);

  // The old addresses still work, the classic page's too.
  for (const address of ['health/events', 'events', '/events']) {
    await page.goto(address);
    await expect(page).toHaveURL(/\/app\/system\?tab=events$/);
  }
});
