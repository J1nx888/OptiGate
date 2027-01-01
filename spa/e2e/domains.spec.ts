import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, openMenu, runTag } from './helpers';

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('sites: add for a person, only some pages, change several, delete', async ({
  page,
  isMobile,
}, testInfo) => {
  const p = runTag(testInfo);
  const site = `e2e-${p}.example`;
  await page.goto('no-such-page');
  const child = (await apiPost(page, '/users', {
    username: `e2e-dom-${p}`,
    display_name: `Dom ${p}`,
    password: 'e2e-kid-password',
  })) as { notice: { params: { name: string } } };
  expect(child.notice.params.name).toBe(`Dom ${p}`);

  // From the sidebar into the SPA page.
  const menu = await openMenu(page, isMobile);
  await menu.getByRole('link', { name: 'Rules' }).click();
  await page.getByRole('tab', { name: 'Sites' }).click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=sites$/);

  // Filter by the new person, then add a wildcard domain for them.
  await page.getByRole('combobox', { name: 'Show sites for' }).click();
  await page.getByRole('option', { name: `Dom ${p} (kid)` }).click();
  await expect(page.getByText(/Sites for/)).toContainText(`Dom ${p}`);
  const add = page.getByRole('form', { name: 'Add a site' });
  await page.getByRole('button', { name: 'Add a site' }).click();
  await expect(add.getByRole('button', { name: `Dom ${p}` })).toBeVisible(); // preselected tag
  await add.getByLabel('Site').fill(`*.${site}`);
  await add.getByRole('button', { name: 'Add site' }).click();
  await expectNotice(page, /^Added /);
  const row = page.getByRole('row', { name: new RegExp(`\\*\\.${site.replace(/\./g, '\\.')}`) });
  await expect(row).toBeVisible();
  await expectNoA11yViolations(page);

  // Its page: allow only some pages, add one from a pasted address, remove it.
  await row.getByRole('link', { name: /^Open / }).click();
  await expect(page).toHaveURL(/\/app\/domains\/\d+$/);
  const mode = page.getByRole('form', { name: 'What is allowed' });
  await mode.getByRole('combobox', { name: 'What is allowed' }).click();
  await page.getByRole('option', { name: 'Only some pages (checked by page)' }).click();
  await mode.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, 'Saved.');
  const paths = page.getByRole('form', { name: 'Add page' });
  await paths.getByLabel('Page address').fill(`https://www.${site}/comics/one`);
  await paths.getByRole('button', { name: 'Add page' }).click();
  await expectNotice(page, 'Path added.');
  const pathRow = page.getByRole('row', { name: /comics/ });
  await expect(pathRow).toContainText('^/comics/one');
  await expectNoA11yViolations(page);
  await pathRow.getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, 'Path removed.');
  await expect(pathRow).toBeHidden();

  // Back to the list (unfiltered): give it to Everyone in bulk, then delete it.
  await page.getByRole('link', { name: /All sites/ }).click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=sites$/);
  await expect(row).toContainText('Only the front page is allowed');
  await expect(row).toContainText(`Dom ${p}`);
  await page.getByRole('button', { name: 'Change several' }).click();
  await row.getByRole('checkbox').check();
  await expectNoA11yViolations(page);
  await page.getByRole('toolbar').getByRole('button', { name: 'Who it applies to' }).click();
  await page.getByRole('checkbox', { name: 'Everyone' }).check();
  await page.getByRole('button', { name: 'Apply to 1' }).click();
  await expectNotice(page, 'Access updated for 1 domain.');
  await expect(row).toContainText('Everyone');
  await page.getByRole('button', { name: 'Done' }).click();
  await row.getByRole('link', { name: /^Open / }).click();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expectNotice(page, 'Domain removed.');
  await expect(page).toHaveURL(/\/app\/rules\?tab=sites$/);
  await expect(row).toBeHidden();
});

test('always allow: an entry in a new group, the group page, rename, delete', async ({
  page,
}, testInfo) => {
  const p = runTag(testInfo);
  const groupName = `E2E group ${p}`;
  // The address from before the Rules page still opens it.
  await page.goto('domains');
  await expect(page).toHaveURL(/\/app\/rules\?tab=sites$/);
  await page.getByRole('button', { name: 'Add a site' }).click();
  await page.getByRole('radio', { name: /^Always allowed/ }).check();
  const form = page.getByRole('form', { name: 'Add a site' });
  await form.getByLabel('Site').fill(`allow-${p}.example`);
  await form.getByRole('combobox', { name: 'Group (optional)' }).fill(groupName);
  await form.getByRole('button', { name: 'Add site' }).click();
  await expectNotice(page, new RegExp(`group “${groupName}”`));

  // The group is one row, found by a site inside it.
  await page.getByRole('searchbox', { name: 'Search sites…' }).fill(`allow-${p}`);
  await page.getByRole('button', { name: 'Search' }).click();
  const groupRow = page.getByRole('row', { name: new RegExp(groupName) });
  await expect(groupRow).toContainText(`Has allow-${p}.example`);
  await expectNoA11yViolations(page);
  await groupRow.getByRole('link', { name: `Open ${groupName}` }).click();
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

  await page.getByRole('button', { name: 'Remove group and its 1 site' }).click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Remove group and its 1 site' })
    .click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=sites$/);
  await expect(page.getByRole('row', { name: new RegExp(groupName) })).toBeHidden();
});
