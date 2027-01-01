import { expect, test } from '@playwright/test';

import { expectNoA11yViolations } from './helpers';

test.describe('Watch page (kid-facing)', () => {
  test.use({ storageState: { cookies: [], origins: [] } }); // no admin session needed

  test('plays an approved video, searches saved results, and asks', async ({ page }) => {
    await page.goto('/watch');
    await expect(page.getByRole('heading', { name: 'Hi, Watch Kid' })).toBeVisible();
    // 127.0.0.1 isn't the canonical address: the page says where to go.
    await expect(page.getByRole('link', { name: 'Open the Watch page' })).toBeVisible();
    await expectNoA11yViolations(page);

    await page.getByRole('button', { name: /^E2E Bunny/ }).click();
    await expect(page.getByRole('dialog', { name: 'E2E Bunny' })).toBeVisible();
    await page.getByRole('button', { name: 'Close' }).click();

    await page.getByRole('button', { name: 'Search YouTube' }).click();
    await page.getByLabel('Search', { exact: true }).fill('robots');
    await page.getByRole('button', { name: 'Search', exact: true }).click();
    await expect(page.getByText(/Saved results from the last/)).toBeVisible();
    // Both Playwright projects share one database: the second finds the
    // request already pending ("Asked", disabled).
    const ask = page.getByRole('button', { name: 'Ask to watch' });
    if (await ask.isVisible()) await ask.click();
    // My requests is a page of its own: the request waits there. (It isn't
    // cancelled here: the two projects share one database and run side by
    // side, so one would take away the request the other is looking at.)
    await page.getByRole('button', { name: /^My requests/ }).click();
    await expect(page.getByRole('heading', { name: 'My requests' })).toBeVisible();
    await expect(page.getByText('Waiting for a parent')).toBeVisible();
    await expect(page.getByRole('button', { name: /^Cancel the request for/ })).toBeVisible();
  });

  test('a long list loads more as it is scrolled and draws only the rows near the screen', async ({
    page,
  }) => {
    await page.goto('/watch');
    await page.getByRole('button', { name: 'E2E Channel', exact: true }).click();
    await expect(page.getByRole('button', { name: /^E2E Bunny/ })).toBeVisible();

    const grid = page.getByTestId('watch-video-grid');
    const end = page.getByText("That's all of them.");

    // The seed has 152 videos here: four pages of 48.
    const toBottom = () =>
      page.evaluate(() => {
        window.scrollTo(0, document.documentElement.scrollHeight);
      });
    await expect(async () => {
      await toBottom();
      await expect(end).toBeVisible({ timeout: 500 });
    }).toPass({ timeout: 20_000 });
    await toBottom();

    await expect(page.getByText('152 videos shown')).toBeAttached();
    await expect(page.getByRole('button', { name: /^E2E Old video 0\b/ })).toBeVisible();
    expect(await grid.getByRole('heading', { level: 3 }).count()).toBeLessThan(100);

    // Rows sit under each other, never on top of one another.
    const rows = await grid.locator('> div').evaluateAll((elements) =>
      elements.map((element) => {
        const box = element.getBoundingClientRect();
        return { top: box.top, bottom: box.bottom };
      }),
    );
    rows.slice(1).forEach((row, index) => {
      expect(row.top).toBeGreaterThanOrEqual(rows[index].bottom);
    });
    await expectNoA11yViolations(page);
  });

  test("a channel's favorites get a tab of their own on its page", async ({ page }) => {
    await page.goto('/watch');
    await page.getByRole('button', { name: 'E2E Channel', exact: true }).click();
    // Both Playwright projects share one database: the other may have
    // starred it already.
    const star = page.getByRole('button', { name: 'Add E2E Elephants to favorites' });
    await expect(page.getByRole('button', { name: /^E2E Elephants/ })).toBeVisible();
    if (await star.isVisible()) await star.click();

    await page.getByRole('tab', { name: 'Favorites (1)' }).click();
    await expect(
      page.getByRole('tabpanel').getByRole('button', { name: /^E2E Elephants/ }),
    ).toBeVisible();
    await expect(
      page.getByRole('tabpanel').getByRole('button', { name: /^E2E Bunny/ }),
    ).toHaveCount(0);
    await expect(page.getByRole('tab', { name: 'Videos (152)' })).toBeVisible();
    await expectNoA11yViolations(page);
  });
});
