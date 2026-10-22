import { expect, test } from '@playwright/test';

import { expectNoA11yViolations } from './helpers';

test('the YouTube page shows people, usage and the Watch address', async ({ page, isMobile }) => {
  await page.goto('integrations/youtube');
  await expect(page.getByRole('heading', { name: 'People' })).toBeVisible();
  await expect(page.getByLabel('YouTube integration for Watch Kid')).toBeChecked();
  await expect(page.getByText('YouTube Kids is not changed by this integration.')).toBeVisible();
  await expect(page.getByText("Today's searches are used up.")).toBeVisible();
  await expect(page.getByRole('link', { name: 'https://optigate.home/watch' })).toBeVisible();
  await expectNoA11yViolations(page);
  if (isMobile) await expect(page.getByRole('button', { name: 'Open menu' })).toBeVisible();
});

test('the API key instructions open from the link next to the key field', async ({ page }) => {
  await page.goto('integrations/youtube');
  await page.getByRole('link', { name: 'How to get an API key' }).click();
  await expect(page.getByRole('heading', { name: 'How to get a YouTube API key' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Step 4: restrict the key' })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('link', { name: '← Back to YouTube' }).click();
  await expect(page.getByRole('heading', { name: 'People' })).toBeVisible();
});

test('a kid request from the Watch page can be declined with a note', async ({ page }) => {
  // The watch spec (or a direct API call) leaves a pending request; make one here.
  await page.request.post('/watch/api/v1/requests', {
    headers: { 'X-OptiGate-Watch': '1' },
    data: { kind: 'video', target_id: 'e2eSaved001' },
  });
  await page.goto('integrations/youtube');
  const row = page.getByRole('row', { name: /E2E Saved Robots/ });
  await row.getByLabel('Note for the kid (optional)').fill('Not yet');
  await row.getByRole('button', { name: 'Decline' }).click();
  await expect(page.getByText('No requests waiting.')).toBeVisible();
});
