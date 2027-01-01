import { expect, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, openMenu, runTag } from './helpers';

const ONE_PIXEL_GIF = Buffer.from(
  'R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
  'base64',
);

/** The toast an action shows, then closed (see users.spec.ts). */
async function expectNotice(page: Page, text: string | RegExp) {
  const toast = page.getByRole('alert').filter({ hasText: text });
  await expect(toast).toBeVisible();
  await toast.getByRole('button', { name: 'Close' }).click();
  await expect(toast).toBeHidden();
}

test('turn Amazon Kindle on for a person, add, edit and remove a book, turn it off', async ({
  page,
  isMobile,
}, testInfo) => {
  const tag = runTag(testInfo);
  const name = `E2E Kindle ${tag}`;
  const asin = `B0${tag.slice(-6)}X9`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', {
    username: `e2e-kindle-${tag}`,
    display_name: name,
    password: 'e2e-kid-password',
  });

  const nav = await openMenu(page, isMobile);
  await nav.getByRole('link', { name: 'Amazon Kindle' }).click();
  await expect(page).toHaveURL(/\/app\/integrations\/kindle(\?|$)/);
  const tab = (label: string) => page.getByRole('tab', { name: label }).click();

  // A failed attempt may have left it on.
  await tab('Setup');
  const turnOn = page.getByRole('button', { name: 'Turn on Kindle approvals' });
  const turnOff = page.getByRole('button', { name: 'Turn off Kindle approvals' });
  await expect(turnOn.or(turnOff)).toBeVisible();
  if (await turnOn.isVisible()) {
    await expectNoA11yViolations(page);
    await turnOn.click();
    await page.getByRole('dialog').getByRole('button', { name: 'Agree' }).click();
    await expectNotice(page, /^Amazon Kindle is on\./);
  }
  await page.getByRole('link', { name: 'How to set up Amazon Kindle' }).click();
  await expect(page.getByRole('heading', { name: 'Step 2: approve a book' })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole('link', { name: '← Back to Amazon Kindle' }).click();

  await tab('Children');
  await page.getByRole('button', { name: `Turn on for ${name}` }).click();
  await expectNotice(page, `Saved Amazon Kindle for ${name}.`);

  const add = page.getByRole('button', { name: 'Add a book' });
  await add.click();
  const form = page.getByRole('form', { name: 'Add a book' });
  await form
    .getByLabel('Amazon link or book ID')
    .fill(`https://www.amazon.com/Treasure-Island-ebook/dp/${asin}/ref=x`);
  await expect(form.getByLabel('Title', { exact: true })).toHaveValue('Treasure Island');
  await form.getByRole('checkbox', { name }).check();
  await expectNoA11yViolations(page);
  await form.getByRole('button', { name: 'Approve' }).click();
  await expectNotice(page, `Approved Treasure Island for ${name}.`);
  await expect(form).toBeHidden();
  await tab('Books');
  const books = page.getByRole('list', { name: 'Approved' });
  await expect(books.getByText(`For ${name}.`)).toBeVisible();
  await expectNoA11yViolations(page);

  await expect(page.getByRole('link', { name: 'Open your Kindle library' })).toBeVisible();

  await add.click();
  await form.getByLabel('Amazon link or book ID').fill('https://a.co/d/abc');
  await form.getByRole('checkbox', { name }).check();
  await form.getByRole('button', { name: 'Approve' }).click();
  await expect(form.getByText(/^Short links don't hold the book's ID/)).toBeVisible();
  await page.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(form).toBeHidden();

  await page.getByRole('button', { name: 'Change: Treasure Island', exact: true }).click();
  await page.getByRole('button', { name: 'Change: the title of Treasure Island' }).click();
  await books.getByLabel('Title', { exact: true }).fill(`Book two ${tag}`);
  await expectNoA11yViolations(page);
  await books.getByRole('button', { name: 'Save' }).click();
  await expectNotice(page, `Saved Book two ${tag}.`);

  await page.getByRole('button', { name: `Remove the approval for Book two ${tag}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, /^Removed the approval for Book two/);
  await expect(page.getByText(`Book two ${tag}`)).toBeHidden();

  // The child's side: the Kids Dashboard answers for this browser's own device.
  await tab('Children');
  await page.getByRole('button', { name: 'Turn on for Watch Kid' }).click();
  await expectNotice(page, 'Saved Amazon Kindle for Watch Kid.');
  await add.click();
  await form.getByLabel('Amazon link or book ID').fill(asin);
  await form.getByLabel('Title', { exact: true }).fill(`Kid book ${tag}`);
  await form.getByRole('checkbox', { name: 'Watch Kid' }).check();
  await form.getByRole('button', { name: 'Approve' }).click();
  await expectNotice(page, `Approved Kid book ${tag} for Watch Kid.`);

  const refusedByPolicy: string[] = [];
  page.on('console', (message) => {
    if (message.text().includes('Content Security Policy')) refusedByPolicy.push(message.text());
  });
  const covers: string[] = [];
  await page.route('https://m.media-amazon.com/**', async (route) => {
    covers.push(route.request().url());
    await route.fulfill({ contentType: 'image/gif', body: ONE_PIXEL_GIF });
  });
  await page.goto('/kids');
  const tiles = page.getByRole('region', { name: 'Your services' });
  await expect(tiles.getByText('Books', { exact: true })).toBeVisible();
  await expect(tiles.getByText(/^Books a parent has said yes to: /)).toBeVisible();
  await page.getByRole('button', { name: /^My Content/ }).click();
  await expect(page.getByText(`Kid book ${tag} is ready to read`)).toBeVisible();
  await page.getByRole('button', { name: /^Amazon Kindle/ }).click();
  const book = page
    .getByRole('list', { name: 'Books' })
    .getByRole('listitem')
    .filter({ hasText: tag });
  await expect(book.getByRole('link', { name: `Kid book ${tag}` })).toHaveAttribute(
    'href',
    `https://read.amazon.com/?asin=${asin}`,
  );
  // Amazon's answer for "no cover" is a 1-pixel picture: the icon takes its place.
  await expect(book.locator('img')).toHaveCount(0);
  expect(covers.some((url) => url.includes(asin))).toBe(true);
  expect(refusedByPolicy).toEqual([]);
  await expectNoA11yViolations(page);

  await page.goto('/app/integrations/kindle?tab=approved');
  await page.getByRole('button', { name: `Change: Kid book ${tag}`, exact: true }).click();
  await page.getByRole('button', { name: `Remove the approval for Kid book ${tag}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expectNotice(page, /^Removed the approval for Kid book/);
  await tab('Children');
  await page.getByRole('button', { name: 'Change: Watch Kid' }).click();
  await page.getByRole('button', { name: 'Turn off for Watch Kid' }).click();
  await expectNotice(page, 'Saved Amazon Kindle for Watch Kid.');

  // Off again: desktop and phone share one database.
  await tab('Setup');
  await turnOff.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Agree' }).click();
  await expectNotice(page, /^Amazon Kindle is off\./);
  await expect(turnOn).toBeVisible();
});
