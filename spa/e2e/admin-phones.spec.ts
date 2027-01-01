import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu } from './helpers';

// Integrations > Away from home (internal #214, #247), which is also a tab of
// Devices. It changes nothing: opening the dashboard from a parent's phone
// needs protection away from home, alerts and a public address, which the
// e2e box doesn't have.
test("the parents' own phones say what they need before they can be turned on", async ({
  page,
  isMobile,
}) => {
  await page.goto('devices?tab=away');
  await expect(page.getByRole('heading', { name: 'Your own phones' })).toBeVisible();

  const menu = await openMenu(page, isMobile);
  await menu.getByRole('link', { name: 'Away from home' }).click();
  await expect(page.getByRole('heading', { name: 'Away from home', level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Your own phones' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Add your phone' })).toBeDisabled();
  await page.getByRole('button', { name: 'Change: Open this dashboard from your phones' }).click();
  const needs = page.getByRole('list', { name: 'What your own phones need' });
  await expect(needs.getByText(/Still needed: Away from home is on/)).toBeVisible();
  await expect(
    page.getByRole('checkbox', { name: 'Open this dashboard from your phones' }),
  ).toBeDisabled();

  for (const setting of [
    'Protection away from home',
    'Home address',
    'Alerts to your phone',
    'The OptiGate app',
  ]) {
    await page.getByRole('button', { name: `Change: ${setting}` }).click();
  }
  await expect(page.getByRole('textbox', { name: 'ntfy server' })).toBeVisible();
  await expectNoA11yViolations(page);
});
