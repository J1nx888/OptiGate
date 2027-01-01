import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, runTag, seed } from './helpers';

test.describe('Kids Dashboard (kid-facing)', () => {
  test.use({ storageState: { cookies: [], origins: [] } }); // no admin session needed

  test('shows who the device belongs to, what applies now and the services turned on', async ({
    page,
  }) => {
    await page.goto('/kids');
    await expect(page.getByRole('heading', { level: 1, name: 'Hi, Watch Kid' })).toBeVisible();
    await expect(page.getByText('Watch tablet')).toBeVisible();
    await expect(page.getByText('Filtered', { exact: true })).toBeVisible();

    const rules = page.getByRole('region', { name: 'Right now' });
    await expect(rules.getByText('No schedule right now')).toBeVisible();

    const tiles = page.getByRole('region', { name: 'Your services' });
    await expect(tiles.getByRole('link', { name: 'Open YouTube' })).toHaveAttribute(
      'href',
      '/watch',
    );
    await expect(page.getByRole('link', { name: 'Something not working?' })).toHaveAttribute(
      'href',
      '/',
    );
    await expectNoA11yViolations(page);
  });

  test('the YouTube tile opens the Watch page', async ({ page }) => {
    await page.goto('/kids');
    await page.getByRole('link', { name: 'Open YouTube' }).click();
    await expect(page).toHaveURL(/\/watch$/);
    await expect(page.getByRole('heading', { name: 'Hi, Watch Kid' })).toBeVisible();
  });

  test('checks whether a site is blocked', async ({ page }) => {
    await page.goto('/kids');
    await page.getByRole('button', { name: 'Check' }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'Is it blocked?' })).toBeVisible();

    const box = page.getByLabel('Site address');
    await box.fill('https://www.youtube.com/watch?v=abc');
    await box.press('Enter');
    await expect(page.getByText('YouTube is watched on the Watch page')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Open the Watch page' })).toBeVisible();
    await expectNoA11yViolations(page);

    await box.fill('e2e-unlisted.example');
    await box.press('Enter');
    await expect(page.getByText('e2e-unlisted.example is allowed')).toBeVisible();

    await box.fill('192.168.1.1');
    await box.press('Enter');
    await expect(page.getByText("That doesn't look like a site address.")).toBeVisible();

    await page.getByRole('button', { name: 'Home' }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'Hi, Watch Kid' })).toBeVisible();
  });

  test('a pasted YouTube video link can be watched or asked for', async ({ page }) => {
    await page.goto('/kids');
    await page.getByRole('button', { name: 'Check' }).click();
    const box = page.getByLabel('Site address');

    await box.fill('https://youtu.be/aqz-KE-bpKQ');
    await box.press('Enter');
    await expect(page.getByText('E2E Bunny')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Watch it' })).toHaveAttribute(
      'href',
      '/watch#channel=UC_x5XG1OV2P6uZZ5FSM9Ttw',
    );

    // The same video the Watch page's saved search asks for: both
    // Playwright projects, and watch.spec.ts, share one database.
    await box.fill('https://www.youtube.com/watch?v=e2eSaved001');
    await box.press('Enter');
    await expect(page.getByText('From Other Channel')).toBeVisible();
    const ask = page.getByRole('button', { name: 'Ask to watch E2E Saved Robots' });
    if (await ask.isVisible()) await ask.click();
    await expect(page.getByText('Video asked for')).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test('a block page link opens Check with the site looked up', async ({ page }) => {
    await page.goto('/kids#check=e2e-unlisted.example');

    await expect(page.getByRole('heading', { level: 1, name: 'Is it blocked?' })).toBeVisible();
    await expect(page.getByLabel('Site address')).toHaveValue('e2e-unlisted.example');
    await expect(page.getByText('e2e-unlisted.example is allowed')).toBeVisible();
    await expect(page).toHaveURL(/\/kids$/);
  });

  test('asks a parent for a blocked site and sees the request waiting', async ({
    page,
  }, testInfo) => {
    const tag = runTag(testInfo);
    const site = `games-${tag}.example`;
    await seed(page, 'kids', tag);

    await page.goto('/kids');
    await page.getByRole('button', { name: 'Check' }).click();
    await page.getByLabel('Site address').fill(site);
    await page.getByLabel('Site address').press('Enter');
    await expect(page.getByText(`${site} is blocked`)).toBeVisible();
    await expect(page.getByText(`kids-${tag} is blocked for you.`)).toBeVisible();

    await page.getByRole('button', { name: `Ask a parent for ${site}` }).click();
    await expect(page.getByText('Waiting for a parent')).toBeVisible();
    await expectNoA11yViolations(page);

    await page.getByRole('button', { name: /^Requests \(\d+\)$/ }).click();
    await expect(page.getByRole('heading', { level: 1, name: 'My requests' })).toBeVisible();
    await expect(page.getByText(site)).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test('lists what a parent approved under New, linked to the Watch page (internal #224)', async ({
    page,
  }, testInfo) => {
    const tag = runTag(testInfo);
    await seed(page, 'news', tag);

    await page.goto('/kids');
    await page.getByRole('button', { name: /^My Content/ }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'New' })).toBeVisible();
    const entry = page.getByRole('link', { name: new RegExp(`News ${tag}`) });
    await expect(entry).toContainText(`A parent said yes to: News ${tag}`);
    await expect(entry).toContainText('A parent wrote: "Have fun"');
    await expect(entry).toHaveAttribute('href', `/watch#channel=UCnews${tag}`);
    await expectNoA11yViolations(page);
  });

  test('lists what is approved, and a child can remove and put back their own (internal #226)', async ({
    page,
  }, testInfo) => {
    const tag = runTag(testInfo);
    await seed(page, 'approved', tag);

    await page.goto('/kids');
    await page.getByRole('button', { name: /^My Content/ }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'My Content' })).toBeVisible();
    const youtube = page.getByRole('button', { name: /^YouTube \d+ channels?, \d+ videos?/ });
    await expect(youtube).toHaveAttribute('aria-expanded', 'false');
    await youtube.click();

    const channels = page.getByRole('list', { name: 'Channels' });
    await expect(channels.getByRole('link', { name: 'E2E Channel' })).toHaveAttribute(
      'href',
      '/watch#channel=UC_x5XG1OV2P6uZZ5FSM9Ttw',
    );
    const videos = page.getByRole('list', { name: 'Videos' });
    const row = videos.getByRole('listitem').filter({ hasText: `Approved ${tag}` });
    await expect(row.getByRole('link', { name: `Approved ${tag}` })).toBeVisible();
    await expectNoA11yViolations(page);

    await row.getByRole('button', { name: `Remove Approved ${tag} from your list` }).click();
    await expect(row.getByText('Hidden')).toBeVisible();
    await expect(row.getByRole('link')).toHaveCount(0);

    await row.getByRole('button', { name: `Put Approved ${tag} back on your list` }).click();
    await expect(row.getByRole('link', { name: `Approved ${tag}` })).toBeVisible();
  });

  test('a "New for you" link opens the channel on the Watch page', async ({ page }) => {
    await page.goto('/watch#channel=UC_x5XG1OV2P6uZZ5FSM9Ttw');

    await expect(page.getByRole('heading', { level: 2, name: 'E2E Channel' })).toBeVisible();
    await expect(page).toHaveURL(/\/watch$/);
  });

  test('can be installed: the page links a manifest whose icons load', async ({ page }) => {
    await page.goto('/kids');
    const href = await page.locator('link[rel="manifest"]').getAttribute('href');
    expect(href).toBe('/kids/manifest.webmanifest');

    const answer = await page.request.get(href ?? '');
    expect(answer.headers()['content-type']).toBe('application/manifest+json');
    const manifest = (await answer.json()) as {
      name: string;
      start_url: string;
      scope: string;
      display: string;
      icons: { src: string; sizes: string }[];
    };
    expect(manifest).toMatchObject({
      name: 'OptiGate Kids',
      start_url: '/kids',
      scope: '/',
      display: 'standalone',
    });
    expect(manifest.icons.map((icon) => icon.sizes)).toEqual(['192x192', '512x512']);

    for (const icon of manifest.icons) {
      expect((await page.request.get(icon.src)).ok()).toBe(true);
    }

    expect(await page.evaluate(() => navigator.serviceWorker.getRegistrations())).toHaveLength(0);
  });

  test('answers nothing about the admin interface', async ({ page }) => {
    const home = await page.request.get('/kids/api/v1/home');
    const text = await home.text();

    expect(home.ok()).toBe(true);
    expect(text).not.toContain('02:00:00:77:77:01');
    expect(text).not.toContain('watchkid');
  });
});
