import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, openGroup, openSeededPhone, runTag, seed } from './helpers';

const GROUPS = [
  'Screen time',
  'Safety scanning',
  'Location and messages',
  'Phone and connection',
  'Device settings',
];

// The phone comes from dashboard/e2e_server.py's seed_words().
test("a managed phone's page: the summary in view, the rest in groups (internal #684)", async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  await page.goto('no-such-page');
  await seed(page, 'words', tag);
  await openSeededPhone(page, tag);

  for (const name of ['Status', 'Pause or lock', 'USB debugging', 'Safety alerts']) {
    await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
  }
  for (const name of GROUPS) {
    const header = page.getByRole('button', { name: new RegExp(`^${name}`) });
    await expect(header).toHaveAttribute('aria-expanded', 'false');
  }
  await expect(page.getByRole('button', { name: 'Remove management' })).toBeHidden();
  await expectNoA11yViolations(page);

  // By keyboard, and still open after a reload.
  await page.getByRole('button', { name: /^Device settings/ }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: 'Remove management' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: 'Remove management' })).toBeVisible();

  for (const name of GROUPS.slice(0, -1)) await openGroup(page, name);
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('open.png'), fullPage: true });

  // A link to a group opens it.
  const connection = page.getByRole('button', { name: /^Phone and connection/ });
  await connection.click();
  await expect(connection).toHaveAttribute('aria-expanded', 'false');
  await page.goto(`${page.url()}#connection`);
  await expect(connection).toHaveAttribute('aria-expanded', 'true');
});

test('Check in now asks the phone and waits for it', async ({ page }, testInfo) => {
  const tag = runTag(testInfo);
  // Away from home is off in the test household, and other tests need it so:
  // only this page is told it is on.
  await page.route(/\/api\/v1\/devices\/\d+$/, async (route) => {
    const response = await route.fetch();
    const device = (await response.json()) as { away: { enabled: boolean } };
    device.away.enabled = true;
    await route.fulfill({ response, json: device });
  });
  await page.goto('no-such-page');
  await seed(page, 'words', tag);
  await openSeededPhone(page, tag);

  // No phone answers here, so the page keeps waiting for it.
  const checkIn = page.getByRole('button', { name: 'Check in now' });
  await checkIn.click();
  await expect(page.getByText(/^Asking the phone to check in\. This can take/)).toBeVisible();
  await expect(checkIn).toBeDisabled();
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('check-in.png') });
});
