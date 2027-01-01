import { expect, type Locator, type Page, test } from '@playwright/test';

import { apiPost, expectNoA11yViolations, runTag, seed } from './helpers';

/** Browsers place a scrolled row to a fraction of a pixel. */
const SLACK_PX = 1;

/** The tab is scrolled into view sideways in its own bar, wherever the bar
 *  itself is on the page. */
const expectInItsBar = (tab: Locator) =>
  expect
    .poll(() =>
      tab.evaluate((element, slack) => {
        const bar = element.closest('.MuiTabs-scroller');
        if (!bar) return false;
        const own = element.getBoundingClientRect();
        const { left, right } = bar.getBoundingClientRect();
        return own.left >= left - slack && own.right <= right + slack;
      }, SLACK_PX),
    )
    .toBe(true);

const fits = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

// Rows come from dashboard/e2e_server.py's seed_home(): a phone with two apps
// and a request for time waiting, an alert, and a site the kid asked for.
test('a child: what waits, answered on their page, then their devices and account', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Home kid ${tag}`;
  await page.goto('no-such-page');
  await seed(page, 'home', tag);

  await page.goto('users');
  await page.getByRole('link', { name: `Open ${kid}`, exact: true }).click();
  await expect(page.getByRole('heading', { level: 1, name: kid })).toBeVisible();

  const waiting = (count: number) =>
    page.getByRole('tab', { name: `Today (${String(count)} waiting for you)`, exact: true });
  await expect(waiting(5)).toBeVisible();
  const alerts = page.getByRole('list', { name: `Alerts about ${kid}` });
  await expect(alerts.getByRole('heading')).toHaveText('Possible bullying, in a picture');
  await expect(page.getByText(`Most used: Game ${tag} 45 min`)).toBeVisible();
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  // Opened here, it still waits, and stays to be read until it is marked.
  await alerts.getByRole('button', { name: 'Open' }).click();
  await expect(alerts.getByRole('region')).toContainText('made-up.png');
  await expect(waiting(5)).toBeVisible();
  await expectNoA11yViolations(page);
  await alerts.getByRole('button', { name: 'We talked about it' }).click();
  await expect(alerts).toHaveCount(0);
  await expect(waiting(4)).toBeVisible();

  // Each answer takes its row away and the count with it.
  await page.getByRole('button', { name: `Allow Game ${tag}`, exact: true }).click();
  await expect(waiting(3)).toBeVisible();
  await page.getByRole('button', { name: `Block Chat ${tag}`, exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Not approved' }).click();
  await expect(waiting(2)).toBeVisible();
  await page.getByRole('button', { name: '15 min', exact: true }).click();
  await expect(waiting(1)).toBeVisible();
  await expect(page.getByText('Phone: 45 min of 1 h 15 min used today')).toBeVisible();
  await expect(page.getByText(`${kid} asks for asked.${tag}.e2e.example`)).toBeVisible();

  // The top card's own actions.
  await page.getByRole('button', { name: `Pause ${kid}`, exact: true }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Pause' }).click();
  await expect(page.getByText(/^Internet paused since/)).toBeVisible();
  await page.getByRole('button', { name: `Resume ${kid}`, exact: true }).click();
  await expect(page.getByRole('button', { name: `Pause ${kid}`, exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Send a message' }).click();
  const message = page.getByRole('dialog', { name: 'Send a message' });
  await expect(message.getByRole('heading', { name: `Message ${kid}` })).toBeVisible();
  await message.getByRole('button', { name: 'Close' }).click();
  await expect(message).toBeHidden();

  // A link to a tab brings it into view, on a phone too.
  const child = new URL(page.url()).pathname;
  const devicesTab = page.getByRole('tab', { name: 'Devices' });
  await page.goto(`${child}?tab=devices`);
  await expect(devicesTab).toHaveAttribute('aria-selected', 'true');
  await expectInItsBar(devicesTab);
  const devices = page.getByRole('list', { name: `${kid}'s devices` });
  await expect(devices.getByRole('listitem')).toHaveCount(1);
  await expect(devices).toContainText('Has the OptiGate app');
  await devices.getByRole('button', { name: /^Pause the internet on/ }).click();
  await expect(devices).toContainText('Paused');
  await devices.getByRole('button', { name: /^Turn the internet back on/ }).click();
  await expect(devices).not.toContainText('Paused');
  await page.getByRole('button', { name: 'Add a device' }).click();
  await expect(page.getByRole('combobox', { name: 'Device' })).toBeVisible();
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  const account = page.getByRole('tab', { name: 'Account' });
  await account.click();
  await expectInItsBar(account);
  await page.getByRole('button', { name: /^Change: Alerts on/ }).click();
  await page.getByRole('button', { name: /^Change: Block apps that skip/ }).click();
  await expect(page.getByRole('switch', { name: 'Refuse them' })).toBeVisible();
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  // A reload comes back to the tab.
  await page.reload();
  await expect(account).toHaveAttribute('aria-selected', 'true');
  await expectInItsBar(account);
});

test('a child: a schedule and a site added for them, and taken away again', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Rules kid ${tag}`;
  const username = `rules-${tag}`;
  await page.goto('no-such-page');
  await apiPost(page, '/users', { username, display_name: kid, password: 'e2e-kid-pw' });
  const { items } = (await (await page.request.get('/api/v1/users')).json()) as {
    items: { id: number; name: string }[];
  };
  const id = String(items.find((child) => child.name === kid)?.id);

  await page.goto(`users/${id}?tab=schedules`);
  await expect(page.getByRole('heading', { name: `When ${kid} has internet` })).toBeVisible();
  const homework = `Homework ${tag}`;
  await page.getByRole('button', { name: 'Add a schedule' }).click();
  const form = page.getByRole('form', { name: 'Add a schedule' });
  await form.getByRole('textbox', { name: 'Name' }).fill(homework);
  await form.getByRole('checkbox', { name: 'Mon', exact: true }).check();
  await expectNoA11yViolations(page);
  await form.getByRole('button', { name: 'Add schedule' }).click();
  await expect(form).toBeHidden();
  const schedule = page
    .getByRole('list', { name: 'Schedules' })
    .getByRole('listitem')
    .filter({ hasText: homework });
  await expect(schedule).toContainText('Mon, 9:00 PM to 6:00 AM. Blocks no categories.');
  await expect(schedule).toContainText(`For ${kid}.`);
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  // Its own page changes it, and leads back here.
  await schedule.getByRole('link', { name: `Change ${homework}` }).click();
  await expect(page.getByRole('heading', { level: 1, name: homework })).toBeVisible();
  await expect(page.getByRole('link', { name: new RegExp(`Back to .*${kid}`) })).toBeVisible();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page).toHaveURL(/\/app\/rules\?tab=schedules$/);

  await page.goto(`users/${id}?tab=sites`);
  const site = `rules.${tag}.e2e.example`;
  await page.getByRole('button', { name: 'Add a site' }).click();
  await page.getByRole('textbox', { name: 'Site' }).fill(site);
  await expectNoA11yViolations(page);
  await page.getByRole('button', { name: 'Add site', exact: true }).click();
  const theirs = page.getByRole('list', { name: `Sites named for ${kid}` });
  await expect(theirs.getByRole('listitem')).toContainText(site);
  await expect(page.getByText(`Off for ${kid}, like everyone`)).toBeVisible();
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  await theirs.getByRole('button', { name: `Remove ${site}` }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expect(page.getByText(`No site is allowed for ${kid} by name yet.`)).toBeVisible();
});

test('a child: what each app may do, and the whole phone', async ({ page }, testInfo) => {
  const tag = runTag(testInfo);
  const kid = `Home kid ${tag}`;
  await page.goto('no-such-page');
  await seed(page, 'home', tag);
  const { items } = (await (await page.request.get('/api/v1/users')).json()) as {
    items: { id: number; name: string }[];
  };
  const id = String(items.find((child) => child.name === kid)?.id);

  // Opened, its alert puts no banner on the pages of the tests after this one.
  await page.goto(`users/${id}`);
  const alerts = page.getByRole('list', { name: `Alerts about ${kid}` });
  await alerts.getByRole('button', { name: 'Open' }).click();
  await expect(alerts.getByRole('region')).toContainText('made-up.png');

  await page.goto(`users/${id}?tab=apps`);
  await expect(page.getByRole('heading', { name: `Apps on ${kid}'s phone` })).toBeVisible();
  const apps = page.getByRole('list', { name: `${kid}'s apps` });
  const game = apps.getByRole('listitem').filter({ hasText: `Game ${tag}` });
  const chat = apps.getByRole('listitem').filter({ hasText: `Chat ${tag}` });
  await expect(game).toContainText('45 min today');
  await expect(chat).toContainText('Waiting for you');
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);

  await game.getByRole('combobox').click();
  await expectNoA11yViolations(page);
  await page.getByRole('option', { name: 'Minutes a day…' }).click();
  const form = page.getByRole('form', { name: `Minutes a day for Game ${tag}` });
  await form.getByRole('textbox', { name: 'Minutes a day' }).fill('60');
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);
  await form.getByRole('button', { name: 'Save' }).click();
  await expect(game.getByRole('combobox')).toHaveText('1 hour a day');
  // The notice lies over a phone's menu until it is closed.
  const saved = page.getByRole('alert').filter({ hasText: 'Saved. The phone applies it' });
  await saved.getByRole('button', { name: 'Close' }).click();

  await chat.getByRole('combobox').click();
  await page.getByRole('option', { name: 'Not allowed' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Not approved' }).click();
  await expect(chat.getByRole('combobox')).toHaveText('Not allowed');

  // The days' limits leave the app's own as it is.
  await page.getByRole('button', { name: 'Change: Phone time' }).click();
  await page.getByRole('textbox', { name: 'Sunday' }).fill('90');
  await expectNoA11yViolations(page);
  expect(await fits(page)).toBe(true);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText('Mon to Sat: 1 h; Sun: 1 h 30 min')).toBeVisible();
  await expect(game.getByRole('combobox')).toHaveText('1 hour a day');

  await page.getByRole('button', { name: 'Change: Install approvals' }).click();
  await page.getByRole('button', { name: 'Turn off install approvals' }).click();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Turn off install approvals' })
    .click();
  await expect(chat.getByRole('combobox')).toHaveText('Allowed');
  await expect(chat).toContainText('Not allowed again once install approvals are on');
  await expectNoA11yViolations(page);
});
