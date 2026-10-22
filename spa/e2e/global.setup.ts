import { expect, test as setup } from '@playwright/test';

import { E2E_PASSWORD, E2E_USER } from './helpers';

setup('sign in once and save the session', async ({ page }) => {
  await page.goto('login');
  await page.getByLabel('Username').fill(E2E_USER);
  await page.getByLabel('Password').fill(E2E_PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  // Only assert that sign-in left the login page: until step 18 migrates
  // the Report, what the landing page shows changes step by step.
  await expect(page).not.toHaveURL(/\/login/);
  await page.context().storageState({ path: 'e2e/.auth/admin.json' });
});
