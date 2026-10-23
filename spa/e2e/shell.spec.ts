import { expect, test } from '@playwright/test';

import { E2E_PASSWORD, E2E_USER, expectNoA11yViolations } from './helpers';

// The shell itself (Not found, login) and the classic addresses, which
// redirect into the new interface since the internal planning notes.

test('the shell passes accessibility checks in light and dark mode', async ({ page }) => {
  await page.goto('no-such-page');
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
  await expect(page).toHaveTitle('OptiGate');
  await expectNoA11yViolations(page);
  await page.emulateMedia({ colorScheme: 'dark' });
  await expect(page.locator('body')).toHaveCSS('background-color', 'rgb(15, 23, 42)');
  await expectNoA11yViolations(page);
});

test('nothing slides or fades when the device asks for reduced motion', async ({ page }) => {
  // Every spec runs this way (playwright.config.ts): a section that is still
  // sliding open can take a tap meant for a button inside it (internal #161).
  await page.goto('no-such-page');
  expect(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches)).toBe(
    true,
  );
  await expect(page.getByRole('button', { name: 'Sign out' })).toHaveCSS(
    'transition-duration',
    '1e-05s',
  );
});

test('the classic addresses open their pages in the new interface', async ({ page }) => {
  // the internal planning notes: bookmarks and an installed app's old start address.
  await page.goto('/');
  await expect(page).toHaveURL(/127\.0\.0\.1:8799\/app\/report$/);
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toBeVisible();
  await page.goto('/settings');
  await expect(page).toHaveURL(/\/app\/settings\/general$/);
  await page.goto('/logout');
  // Signed in, so it opens the Report (Sign out is in the top bar).
  await expect(page).toHaveURL(/\/app\/report$/);
  // No way back to the classic pages is offered.
  await expect(page.getByRole('link', { name: 'Classic interface' })).toHaveCount(0);
});

test.describe('signing in and out', () => {
  // Its own session: signing out ends a session server-side, so this test
  // must not use (and revoke) the saved one the other tests share.
  test.use({ storageState: { cookies: [], origins: [] } });

  test('a signed-out visitor is sent to the login page and back after signing in', async ({
    page,
  }) => {
    await page.goto('no-such-page');
    await expect(page).toHaveURL(/\/app\/login\?next=%2Fno-such-page$/);
    await expect(page).toHaveTitle('Sign in to OptiGate');
    await expectNoA11yViolations(page);

    await page.getByLabel('Username').fill(E2E_USER);
    await page.getByLabel('Password').fill('wrong-password');
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('alert')).toHaveText("That username or password isn't right.");

    await page.getByLabel('Password').fill(E2E_PASSWORD);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page).toHaveURL(/\/app\/no-such-page$/);

    // The session cookie is HttpOnly and SameSite=Strict.
    const cookie = (await page.context().cookies()).find((c) => c.name === 'og_session');
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe('Strict');

    await page.getByRole('button', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/app\/login/);
    expect((await page.request.get('/api/v1/meta')).status()).toBe(401);
  });
});
