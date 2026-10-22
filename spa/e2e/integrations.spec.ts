import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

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
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await nav.getByRole('button', { name: 'Integrations' }).click();
  await nav.getByRole('link', { name: 'Crunchyroll' }).click();
  await expect(page).toHaveURL(/\/app\/integrations\/crunchyroll$/);

  // Off on a fresh install: only the setup card. Turning it on needs the
  // admin to agree to what will change. (Desktop and phone share one
  // database, and a retry may find it on already, so it is left on.)
  const turnOn = page.getByRole('button', { name: 'Turn on Crunchyroll integration' });
  const people = page.getByRole('heading', { name: 'People' });
  await expect(turnOn.or(people)).toBeVisible();
  if (await turnOn.isVisible()) {
    await expect(page.getByText(/Crunchyroll integration is off/)).toBeVisible();
    await expectNoA11yViolations(page);
    await turnOn.click();
    const dialog = page.getByRole('dialog', { name: 'Turn on Crunchyroll integration?' });
    await expect(dialog.getByText(/Nobody is signed out of Crunchyroll/)).toBeVisible();
    await expectNoA11yViolations(page);
    await dialog.getByRole('button', { name: 'Agree' }).click();
    await expectNotice(page, /^Crunchyroll integration is on\./);
  }
  await expect(people).toBeVisible();
  // The sidebar says so too (on a phone the menu has closed again).
  if (!isMobile) await expect(nav.getByRole('link', { name: 'Crunchyroll On' })).toBeVisible();

  const form = page.getByRole('form', { name: 'Approve a show for one or more users' });
  // A name is given, so no Crunchyroll lookup runs.
  await form
    .getByLabel('Paste a new Crunchyroll series URL')
    .fill(`https://www.crunchyroll.com/series/GE2E${tag.toUpperCase()}/x`);
  await form.getByLabel('Name (auto-filled, editable)').fill(`Show ${tag}`);
  await form.getByRole('checkbox', { name }).check();
  await form.getByRole('button', { name: 'Approve show' }).click();
  await expectNotice(page, `Approved Show ${tag} for 1 user.`);

  const row = page.getByRole('row', { name: new RegExp(`Show ${tag}`) });
  await expect(row).toContainText(name);
  // Approving a show for someone switches the integration on for them.
  const mine = page.getByLabel(`Crunchyroll integration for ${name}`);
  await expect(mine).toBeChecked();
  await expectNoA11yViolations(page);

  await row.getByRole('button', { name: `Remove for ${name} only` }).click();
  await expectNotice(page, 'Removed.');
  await expect(row).toBeHidden();

  // Their own switch: off after agreeing, and the popup says what that means.
  await mine.click();
  const off = page.getByRole('dialog', { name: `Switch Crunchyroll integration off for ${name}?` });
  await expect(off.getByText(/is no longer restricted by it/)).toBeVisible();
  await off.getByRole('button', { name: 'Agree' }).click();
  await expectNotice(page, new RegExp(`is off for ${name}\\.`));
  await expect(mine).not.toBeChecked();

  // The classic page's address opens the new one.
  await page.goto('/integrations/crunchyroll');
  await expect(page).toHaveURL(/\/app\/integrations\/crunchyroll$/);
});
