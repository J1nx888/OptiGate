import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, openGroup, openSeededPhone, runTag, seed } from './helpers';

// Rows come from dashboard/e2e_server.py's seed_words().
test('safety words: shown as text when opened, and which alerts push', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  await page.goto('no-such-page');
  await seed(page, 'words', tag);
  await openSeededPhone(page, tag);

  const alerts = page.locator('#safety-alerts');
  await expect(alerts.getByText(/Possible self-harm/)).toBeVisible();
  await expect(alerts.getByText(/should not be here/)).toHaveCount(0);

  await alerts
    .getByRole('listitem')
    .filter({ hasText: 'Possible self-harm' })
    .getByRole('button', { name: 'Open' })
    .click();
  const opened = alerts.getByRole('region', { name: /Possible self-harm/ });
  await expect(opened.locator('mark')).toHaveText(['<i>you</i> should not be here']);
  await expect(opened.getByText('a line before', { exact: true })).toBeVisible();
  await expect(opened.getByText('self-harm, bullying')).toBeVisible();
  await expect(opened.getByText(/call or text 988/)).toBeVisible();
  await expect(opened.getByText(/has no picture for this alert/)).toBeVisible();
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('words.png') });
  await alerts.getByRole('button', { name: 'Close' }).click();

  await openGroup(page, 'Safety scanning');
  // The phone reads words, so every category is offered; sexual pictures are never off.
  await page.getByRole('combobox', { name: 'Sexual pictures' }).click();
  await expect(page.getByRole('option')).toHaveText(['Push', 'List only']);
  await page.keyboard.press('Escape');
  await page.getByRole('combobox', { name: 'Swearing' }).click();
  await page.getByRole('option', { name: 'List only' }).click();
  await expect(page.getByRole('combobox', { name: 'Swearing' })).toHaveText('List only');
  await page.reload();
  await expect(page.getByRole('combobox', { name: 'Swearing' })).toHaveText('List only');
  await expect(page.getByRole('combobox', { name: 'Self-harm' })).toHaveText('Push');
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('categories.png'), fullPage: true });

  await page.goto('events');
  await expect(
    page.getByText(new RegExp(`E2E phone ${tag}'s safety alerts for profanity`)).first(),
  ).toBeVisible();
});
