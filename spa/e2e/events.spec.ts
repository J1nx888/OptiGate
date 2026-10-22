import { expect, request, test } from '@playwright/test';

import { expectNoA11yViolations, runTag } from './helpers';

test('a failed login shows up on the Events page, in the new interface', async ({
  page,
  baseURL,
  isMobile,
}, testInfo) => {
  // Seed a real event: one failed login from a separate, anonymous context.
  // The limiter (5 failures a minute per IP) is then told to forget it, so
  // repeated runs never lock a later sign-in out.
  const origin = (baseURL ?? '').replace(/app\/$/, '');
  const anonymous = await request.newContext({ baseURL: origin });
  const marker = `e2e-events-${runTag(testInfo)}`;
  await anonymous.post('/api/v1/auth/login', { data: { username: marker, password: 'wrong' } });
  await anonymous.post('/e2e-only/forget-failed-logins');
  await anonymous.dispose();

  // Reached through the sidebar (under Health), it stays in the SPA.
  await page.goto('no-such-page');
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await nav.getByRole('button', { name: 'Health' }).click();
  await nav.getByRole('link', { name: 'Events' }).click();
  await expect(page).toHaveURL(/\/app\/health\/events$/);
  await expect(page).toHaveTitle('Health · Events · OptiGate');
  await expect(page.getByRole('heading', { name: 'System events' })).toBeVisible();

  const row = page.getByRole('row', { name: new RegExp(marker) });
  await expect(row).toBeVisible();
  await expect(row).toContainText('dashboard_admin_login');
  await expect(row).toContainText('error');

  const search = page.getByRole('searchbox', { name: 'Search events…' });
  await search.fill('nothing-matches-this');
  await expect(row).toBeHidden();
  await search.fill(marker);
  await expect(row).toBeVisible();
  await expectNoA11yViolations(page);

  // The old address still works.
  await page.goto('events');
  await expect(page).toHaveURL(/\/app\/health\/events$/);

  // So does the classic page's address.
  await page.goto('/events');
  await expect(page).toHaveURL(/\/app\/health\/events$/);
});
