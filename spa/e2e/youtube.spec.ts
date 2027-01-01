import { expect, test } from '@playwright/test';

import { expectNoA11yViolations } from './helpers';

test('the first page lists the integrations and opens YouTube', async ({ page }) => {
  await page.goto('integrations');
  const youtube = page
    .getByRole('list', { name: 'Integrations' })
    .getByRole('listitem')
    .filter({ hasText: 'YouTube' });
  await expect(youtube.getByText(/^Only channels and videos you approve\. For /)).toBeVisible();
  await expectNoA11yViolations(page);
  await youtube.getByRole('link', { name: 'Open YouTube' }).click();
  await expect(page.getByRole('heading', { name: 'YouTube', level: 1 })).toBeVisible();
  await page.getByRole('link', { name: '← All integrations' }).click();
  await expect(youtube).toBeVisible();
});

test('YouTube shows its children, the use of the key and the Watch address', async ({ page }) => {
  await page.goto('integrations/youtube?tab=children');
  await page.getByRole('button', { name: 'Change: Watch Kid' }).click();
  await expect(page.getByLabel('YouTube search for Watch Kid')).toBeVisible();
  await expectNoA11yViolations(page);

  await page.getByRole('tab', { name: 'Setup' }).click();
  await expect(page.getByText(/Searches are used up\./)).toBeVisible();
  await page.getByRole('button', { name: 'Read' }).click();
  await expect(page.getByText(/YouTube Kids is never changed/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'https://optigate.home/watch' })).toBeVisible();
  await page.getByRole('button', { name: 'See more' }).click();
  await expect(page.getByText("Today's searches are used up.")).toBeVisible();
  await expectNoA11yViolations(page);
});

test('the API key instructions open from the link next to the key field', async ({ page }) => {
  await page.goto('integrations/youtube?tab=setup');
  await page.getByRole('button', { name: 'Change: Google key' }).click();
  await page.getByRole('link', { name: 'How to get the key' }).click();
  await expect(
    page.getByRole('heading', { name: 'How to get the Google key for YouTube' }),
  ).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Step 4: restrict the key' })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('link', { name: '← Back to YouTube' }).click();
  await expect(page.getByRole('heading', { name: 'YouTube', level: 1 })).toBeVisible();
});

test('a child’s request from the Watch page can be declined with a note', async ({ page }) => {
  // The watch spec (or a direct API call) leaves a pending request; make one here.
  await page.request.post('/watch/api/v1/requests', {
    headers: { 'X-OptiGate-Watch': '1' },
    data: { kind: 'video', target_id: 'e2eSaved001' },
  });
  await page.goto('integrations/youtube');
  const row = page
    .getByRole('list', { name: 'Waiting for you' })
    .getByRole('listitem')
    .filter({ hasText: 'E2E Saved Robots' });
  await row.getByRole('button', { name: /^More about/ }).click();
  await row.getByLabel('Note for the child (optional)').fill('Not yet');
  await row.getByRole('button', { name: 'Decline' }).click();
  await expect(row).toBeHidden();
});
