import { expect, type Page, test } from '@playwright/test';

import { expectNoA11yViolations, openMenu, runTag, seed } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

// Rows come from dashboard/e2e_server.py's seed_report(), asked for here: a
// kid rep-<label> with one blocked, one allowed and one asked-for row, one
// filter-list block that stays hidden, and an hour of counted lookups.
test('activity: filters, a blocked row allowed, each part of the page', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const kid = `Report kid ${p}`;
  const blocked = `blocked.${p}.e2e.example`;
  await page.goto('no-such-page');
  await seed(page, 'report', p);
  const menu = await openMenu(page, isMobile);
  await menu.getByRole('button', { name: 'Activity' }).click();
  await menu.getByRole('link', { name: 'Activity' }).click();
  await expect(page).toHaveURL(/\/app\/report$/);
  await expect(page.getByRole('heading', { name: 'What happened' })).toBeVisible();

  // Only this project's kid; a choice counts at once.
  await page.getByRole('combobox', { name: 'Who' }).click();
  await page.getByRole('option', { name: `${kid} (kid)` }).click();
  await expect(page).toHaveURL(/target=user%3A\d+/);
  const target = new URL(page.url()).searchParams.get('target') ?? '';
  await expect(
    page.getByText(`Today: 3 things recorded for ${kid}, 2 blocked (67%).`),
  ).toBeVisible();
  // The filter-list block is counted, not listed.
  await expect(page.getByText(/Not counted: 1 block from filter lists/)).toBeVisible();
  const happened = page.getByRole('list', { name: 'What happened' });
  await expect(happened.getByText(`ok.${p}.e2e.example`)).toBeVisible();
  await expect(happened.getByText(`ads.${p}.e2e.example`)).toBeHidden();
  await expect(happened.getByRole('listitem').filter({ hasText: blocked })).toContainText(
    "This site isn't allowed for this person or device.",
  );
  await expectNoA11yViolations(page);

  await page.getByRole('combobox', { name: 'Show' }).click();
  await page.getByRole('option', { name: 'Blocked only' }).click();
  await expect(page).toHaveURL(/target=user%3A\d+&status=blocked/);
  await expect(happened.getByText(`ok.${p}.e2e.example`)).toBeHidden();

  // The other two parts keep the choices.
  await page.getByRole('tab', { name: 'Most visited' }).click();
  await expect(page.getByRole('list', { name: 'Most visited' }).getByText(blocked)).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('tab', { name: 'What happened' }).click();

  // Allow the block for the kid; the Domains page then lists it for them.
  await happened.getByRole('button', { name: `Allow for ${kid}: ${blocked}` }).click();
  await expectNotice(page, `Approved ${blocked} for rep-${p}.`);
  await page.goto(`domains?target=${encodeURIComponent(target)}`);
  await expect(
    page.getByRole('row', { name: new RegExp(`blocked\\.${p}\\.e2e\\.example`) }),
  ).toBeVisible();
});

test('activity: every name looked up, from its old address', async ({ page }, testInfo) => {
  await page.goto('no-such-page');
  await seed(page, 'report', runTag(testInfo));
  await page.goto('report#dns-activity');

  await expect(page.getByRole('heading', { name: 'Every name looked up' })).toBeVisible();
  // Every seeded run adds the same lookups, 12% unwanted.
  await page.getByRole('button', { name: /^Ads, trackers and malware/ }).click();
  await expect(page.getByText(/were ads, trackers or malware \(12%\)/)).toBeVisible();
  for (const part of ['Your own rules', 'Busiest devices', 'Busiest hours', 'Whole house']) {
    await page.getByRole('button', { name: new RegExp(`^${part}`) }).click();
  }
  // No DNS server here.
  await expect(
    page.getByText("Not available: OptiGate can't read the DNS server's access key."),
  ).toBeVisible();
  await expectNoA11yViolations(page);
});
