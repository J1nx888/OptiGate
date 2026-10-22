import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, runTag, seed } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

// Rows come from dashboard/e2e_server.py's seed_report(), asked for here: a
// kid rep-<label> with one blocked, one allowed and one pending row, and one
// AdGuard block that stays hidden.
test('report: filter, stat links, dismiss a request, approve a block', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const kid = `rep-${p}`;
  await page.goto('no-such-page');
  await seed(page, 'report', p);
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: /^Report/ })
    .click();
  await expect(page).toHaveURL(/\/app\/report$/);
  await expect(page.getByRole('heading', { name: 'Recent activity' })).toBeVisible();

  // The traffic figures: every seeded run adds the same lookups, 12% unwanted.
  await expect(page.getByRole('heading', { name: 'Unwanted traffic' })).toBeVisible();
  await expect(page.getByText('12%', { exact: true })).toBeVisible();
  await expect(page.getByText(/DNS lookups were ads, trackers or malware\./)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'What your rules blocked' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Busiest hours' })).toBeVisible();
  await expectNoA11yViolations(page);

  // Filter to this project's kid.
  const filter = page.getByRole('form', { name: 'Filter' });
  await filter.getByRole('combobox', { name: 'Kid, group or device' }).click();
  await page.getByRole('option', { name: `Report kid ${p} (kid)` }).click();
  await filter.getByRole('button', { name: 'Apply' }).click();
  await expect(page).toHaveURL(/target=user%3A\d+/);
  const target = new URL(page.url()).searchParams.get('target') ?? '';
  const activity = page.getByRole('table', { name: 'Recent activity' });
  await expect(activity.getByRole('row', { name: new RegExp(`ok\\.${p}\\.e2e`) })).toBeVisible();

  // Result says who decided it; the AdGuard block is counted, not listed.
  await expect(
    activity.getByRole('row', { name: new RegExp(`blocked\\.${p}\\.e2e`) }),
  ).toContainText('Blocked: not allowed for this person or device');
  await expect(page.getByText('1 ad or tracker blocked by AdGuard is not shown.')).toBeVisible();
  await expect(activity.getByRole('row', { name: new RegExp(`ads\\.${p}\\.e2e`) })).toBeHidden();

  // The Blocked tile filters to blocks only, keeping the kid.
  await page.getByRole('link', { name: /Blocked/ }).click();
  await expect(page).toHaveURL(/status=blocked/);
  await expect(page).toHaveURL(/target=user%3A\d+/);
  await expect(activity.getByRole('row', { name: new RegExp(`ok\\.${p}\\.e2e`) })).toBeHidden();
  await expect(
    activity.getByRole('row', { name: new RegExp(`blocked\\.${p}\\.e2e`) }),
  ).toBeVisible();

  // The pending card ignores the filter. Dismiss this project's request.
  const pending = page.getByRole('table', { name: 'Pending approval requests' });
  const asked = pending.getByRole('row', { name: new RegExp(`asked\\.${p}\\.e2e`) });
  await asked.getByRole('button', { name: 'Dismiss' }).click();
  await expectNotice(page, 'Dismissed.');
  await expect(asked).toBeHidden();
  await expectNoA11yViolations(page);

  // Approve the block for the kid; the Domains page then lists it for them.
  const blocked = activity.getByRole('row', { name: new RegExp(`blocked\\.${p}\\.e2e`) });
  await blocked.getByRole('button', { name: `Approve for ${kid}` }).click();
  await expectNotice(page, `Approved blocked.${p}.e2e.example for ${kid}.`);
  await page.goto(`domains?target=${encodeURIComponent(target)}`);
  await expect(
    page.getByRole('row', { name: new RegExp(`blocked\\.${p}\\.e2e\\.example`) }),
  ).toBeVisible();
});
