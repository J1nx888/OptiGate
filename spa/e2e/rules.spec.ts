import { expect, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag } from './helpers';

test('can they open it: a blocked site names its rule, and Allow for the child lifts it', async ({
  page,
}, testInfo) => {
  const p = runTag(testInfo);
  const site = `check-${p}.example`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', {
    username: `e2e-chk-${p}`,
    display_name: `Chk ${p}`,
    password: 'e2e-kid-password',
  });
  const people = (await (await page.request.get('/api/v1/lookups/entities')).json()) as {
    users: { id: number; username: string }[];
  };
  const child = people.users.find((user) => user.username === `e2e-chk-${p}`)?.id;
  const nobody = { is_global: false, user_ids: [], group_ids: [], device_ids: [] };
  const digits = p.slice(-6).match(/../g)?.join(':') ?? '';
  await apiPost(page, '/devices', {
    mac_address: `02:00:${testInfo.project.name === 'phone' ? '02' : '01'}:${digits}`,
    label: `Chk tablet ${p}`,
    assignment: `user:${String(child)}`,
  });
  await apiPost(page, '/categories', { name: `Chk games ${p}`, subscription_url: '' });
  const categories = (await (await page.request.get('/api/v1/categories')).json()) as {
    items: { id: number; name: string }[];
  };
  const category = String(categories.items.find((c) => c.name === `Chk games ${p}`)?.id);
  await apiPost(page, `/categories/${category}/domains`, {
    pattern: site,
    is_regex: false,
  });
  const session = (await (await page.request.get('/api/v1/auth/session')).json()) as {
    csrf_token: string;
  };
  const given = await page.request.put(`/api/v1/categories/${category}/access`, {
    data: { access: { ...nobody, user_ids: [child] } },
    headers: { 'X-CSRF-Token': session.csrf_token },
  });
  expect(given.ok(), await given.text()).toBeTruthy();

  await page.goto('rules');
  const form = page.getByRole('form', { name: 'Can they open it?' });
  await form.getByRole('combobox', { name: 'Who' }).click();
  await page.getByRole('option', { name: `Chk ${p}`, exact: true }).click();
  await form.getByRole('textbox', { name: 'Site' }).fill(site);
  await form.getByRole('button', { name: 'Check' }).click();

  // Nothing filters here, which comes before the answer.
  const answer = page.getByRole('region', { name: 'Answer' });
  await expect(answer.getByRole('alert')).toContainText("isn't certain");
  await expect(answer).toContainText(`Chk games ${p} is always blocked.`);
  await expect(answer.getByRole('link', { name: 'Open the rule' })).toHaveAttribute(
    'href',
    `/app/categories/${category}`,
  );
  await expectNoA11yViolations(page);

  await answer.getByRole('button', { name: `Allow for Chk ${p}` }).click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: `Allow for Chk ${p}` })
    .click();

  // The category no longer blocks it; the lists can't be asked for a device with no address.
  await expect(answer).toContainText("This device isn't connected right now");
  await page.getByRole('tab', { name: 'Sites' }).click();
  await page.getByRole('searchbox', { name: 'Search sites…' }).fill(site);
  await page.getByRole('button', { name: 'Search' }).click();
  const row = page.getByRole('row', { name: new RegExp(site.replace(/\./g, '\\.')) });
  await expect(row).toContainText('Always allowed');
  await expect(row).toContainText(`Chk ${p}`);
});
