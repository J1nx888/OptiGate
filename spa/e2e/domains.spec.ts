import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('domains: add for a person, bump + a path, bulk access, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const site = `e2e-${p}.example`;
  await page.goto('no-such-page');
  const user = (await apiPost(page, '/users', {
    username: `e2e-dom-${p}`,
    display_name: `Dom ${p}`,
    password: 'e2e-kid-password',
  })) as { notice: { params: { username: string } } };
  expect(user.notice.params.username).toBe(`e2e-dom-${p}`);

  // From the sidebar into the SPA page.
  if (isMobile) await page.getByRole('button', { name: 'Open menu' }).click();
  await page
    .getByRole('navigation', { name: 'Main navigation' })
    .getByRole('link', { name: 'Domains' })
    .click();
  await expect(page).toHaveURL(/\/app\/domains$/);

  // Filter by the new person, then add a wildcard domain for them.
  await page.getByRole('combobox', { name: 'Show domains for' }).click();
  await page.getByRole('option', { name: `Dom ${p} (kid)` }).click();
  await expect(page.getByText(/Showing domains assigned to/)).toContainText(`Dom ${p}`);
  const add = page.getByRole('form', { name: 'Add a domain' });
  await expect(add.getByRole('button', { name: `Dom ${p}` })).toBeVisible(); // preselected tag
  await add.getByLabel('Pattern').fill(`*.${site}`);
  await add.getByRole('button', { name: 'Add domain' }).click();
  await expectNotice(page, /^Added /);
  const row = page.getByRole('row', { name: new RegExp(`\\*\\.${site.replace(/\./g, '\\.')}`) });
  await expect(row).toBeVisible();
  await expectNoA11yViolations(page);

  // Its page: switch to bump, add a path from a pasted URL, remove it.
  await row.getByRole('link', { name: 'Manage' }).click();
  await expect(page).toHaveURL(/\/app\/domains\/\d+$/);
  const mode = page.getByRole('form', { name: 'Mode' });
  await mode.getByRole('combobox', { name: 'Mode' }).click();
  await page.getByRole('option', { name: 'bump (decrypt, path rules)' }).click();
  await mode.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  const paths = page.getByRole('form', { name: 'Add path' });
  await paths.getByLabel('Path or URL').fill(`https://www.${site}/comics/one`);
  await paths.getByRole('button', { name: 'Add path' }).click();
  await expectNotice(page, 'Path added.');
  const pathRow = page.getByRole('row', { name: /comics/ });
  await expect(pathRow).toContainText('^/comics/one');
  await expectNoA11yViolations(page);
  await pathRow.getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Path removed.');
  await expect(pathRow).toBeHidden();

  // Back to the list (unfiltered): give it to Everyone in bulk, then delete it.
  await page.getByRole('link', { name: /All domains/ }).click();
  await expect(page).toHaveURL(/\/app\/domains$/);
  await row.getByRole('checkbox').check();
  await page.getByRole('toolbar').getByRole('button', { name: 'Manage access' }).click();
  const domainsCard = page.locator('.MuiCard-root', {
    has: page.getByRole('heading', { name: /^Domains/ }),
  });
  await domainsCard.getByRole('checkbox', { name: 'Everyone' }).check();
  await page.getByRole('button', { name: 'Apply to checked domains' }).click();
  await expectNotice(page, 'Access updated for 1 domain.');
  await expect(row).toContainText('Everyone');
  await row.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Domain removed.');
  await expect(row).toBeHidden();
});

test('always allow: an entry in a new group, the group page, rename, delete', async ({
  page,
}, testInfo) => {
  const p = runTag(testInfo);
  const groupName = `E2E group ${p}`;
  await page.goto('domains');
  const form = page.getByRole('form', { name: 'Add always-allow domain' });
  await form.getByLabel('Pattern').fill(`allow-${p}.example`);
  await form.getByRole('combobox', { name: 'Group (optional)' }).fill(groupName);
  await form.getByRole('button', { name: 'Add always-allow domain' }).click();
  await expectNotice(page, new RegExp(`group “${groupName}”`));

  await page.getByRole('button', { name: new RegExp(groupName) }).click();
  await page.getByRole('link', { name: 'Manage group' }).click();
  await expect(page).toHaveURL(/\/app\/allowlist-groups\/\d+$/);
  await expect(page.getByRole('heading', { level: 1 })).toContainText(groupName);
  await expectNoA11yViolations(page);

  const name = page.getByRole('form', { name: 'Name' });
  await name.getByRole('textbox', { name: 'Name' }).fill(`${groupName} renamed`);
  await name.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  await expect(page.getByRole('heading', { level: 1 })).toContainText(`${groupName} renamed`);

  await page
    .getByRole('row', { name: new RegExp(`allow-${p}`) })
    .getByRole('link', { name: 'Edit' })
    .click();
  await expect(page).toHaveURL(/\/app\/allowlist\/\d+\?from=allowlist_group:\d+$/);
  await expect(page.getByText(/which decides who this applies to/)).toBeVisible();
  await expectNoA11yViolations(page);
  await page
    .getByRole('link', { name: `${groupName} renamed` })
    .first()
    .click();

  await page.getByRole('button', { name: 'Remove group and its 1 domain' }).click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Remove group and its 1 domain' })
    .click();
  await expect(page).toHaveURL(/\/app\/domains$/);
  await expect(page.getByRole('button', { name: new RegExp(groupName) })).toBeHidden();
});
