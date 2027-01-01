import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, openMenu, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('turn Crunchyroll on, approve a show for a user, remove it, switch them off', async ({
  page,
  isMobile,
}, testInfo) => {
  const tag = runTag(testInfo);
  const name = `E2E CR ${tag}`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', {
    username: `e2e-cr-${tag}`,
    display_name: name,
    password: 'e2e-kid-password',
  });

  // Reached through the sidebar's Integrations group, it stays in the SPA.
  const nav = await openMenu(page, isMobile);
  await nav.getByRole('link', { name: 'Crunchyroll' }).click();
  await expect(page).toHaveURL(/\/app\/integrations\/crunchyroll(\?|$)/);

  // Turning it on needs the admin to agree to what will change. (Desktop
  // and phone share one database, and a retry may find it on already, so
  // it is left on.)
  const title = page.getByRole('heading', { name: 'Crunchyroll', level: 1 });
  await expect(title).toBeVisible();
  await page.getByRole('tab', { name: 'Setup' }).click();
  const turnOn = page.getByRole('button', { name: 'Turn on Crunchyroll approvals' });
  const turnOff = page.getByRole('button', { name: 'Turn off Crunchyroll approvals' });
  await expect(turnOn.or(turnOff)).toBeVisible();
  if (await turnOn.isVisible()) {
    await expect(page.getByText('Off. When on, only shows you approve play.')).toBeVisible();
    await expectNoA11yViolations(page);
    await turnOn.click();
    const dialog = page.getByRole('dialog', { name: 'Turn on Crunchyroll integration?' });
    await expect(dialog.getByText(/Nobody is signed out of Crunchyroll/)).toBeVisible();
    await expectNoA11yViolations(page);
    await dialog.getByRole('button', { name: 'Agree' }).click();
    await expectNotice(page, /^Crunchyroll integration is on\./);
  }
  await expect(turnOff).toBeVisible();
  // The sidebar says so too (on a phone the menu has closed again).
  if (!isMobile) await expect(nav.getByRole('link', { name: 'Crunchyroll On' })).toBeVisible();

  await page.getByRole('button', { name: 'Add a show' }).click();
  const form = page.getByRole('form', { name: 'Add a show' });
  // A name is given, so no Crunchyroll lookup runs.
  await form
    .getByLabel('Paste a Crunchyroll link')
    .fill(`https://www.crunchyroll.com/series/GE2E${tag.toUpperCase()}/x`);
  await form.getByLabel('Name (filled in from the link)').fill(`Show ${tag}`);
  await form.getByRole('checkbox', { name }).check();
  await form.getByRole('button', { name: 'Approve' }).click();
  await expectNotice(page, `Approved Show ${tag} for 1 user.`);

  await page.getByRole('tab', { name: 'Shows' }).click();
  const row = page
    .getByRole('list', { name: 'Approved' })
    .getByRole('listitem')
    .filter({ hasText: `Show ${tag}` })
    .first();
  await expect(row).toContainText(`For ${name}.`);
  await expectNoA11yViolations(page);
  await row.getByRole('button', { name: `Change: Show ${tag}` }).click();
  await row.getByRole('button', { name: `Remove Show ${tag} for ${name} only` }).click();
  await expectNotice(page, 'Removed.');
  await expect(row).toBeHidden();

  // Approving a show for someone switched the integration on for them. Off
  // again after agreeing, and the question says what that means.
  await page.getByRole('tab', { name: 'Children' }).click();
  await page.getByRole('button', { name: `Change: ${name}` }).click();
  await page.getByRole('button', { name: `Turn off for ${name}` }).click();
  const off = page.getByRole('dialog', { name: `Switch Crunchyroll integration off for ${name}?` });
  await expect(off.getByText(/is no longer restricted by it/)).toBeVisible();
  await off.getByRole('button', { name: 'Agree' }).click();
  await expectNotice(page, new RegExp(`is off for ${name}\\.`));
  await expect(page.getByRole('button', { name: `Turn on for ${name}` })).toBeVisible();

  // The classic page's address opens the new one.
  await page.goto('/integrations/crunchyroll');
  await expect(page).toHaveURL(/\/app\/integrations\/crunchyroll(\?|$)/);
});
