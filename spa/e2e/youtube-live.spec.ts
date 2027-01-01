import { expect, test } from '@playwright/test';

import { expectNoA11yViolations, runTag, seed } from './helpers';

// internal #310: a kid asks for live streams from a channel they already have;
// a parent answers. Everything is under this attempt's own channel.
test('a kid finds a live stream and asks; a parent allows it and then all live streams', async ({
  page,
  browser,
}, testInfo) => {
  const tag = runTag(testInfo);
  await seed(page, 'live', tag);

  // The kid: no admin session.
  const kidContext = await browser.newContext({
    baseURL: testInfo.project.use.baseURL,
    storageState: { cookies: [], origins: [] },
  });
  const kid = await kidContext.newPage();
  await kid.goto('/watch');
  await kid.getByRole('button', { name: `Live ${tag}`, exact: true }).click();
  await expect(kid.getByText('Live streams are off for this channel.')).toBeVisible();
  await kid.getByRole('button', { name: 'Check for live streams' }).click();
  const stream = kid.locator('.MuiCard-root', { hasText: `Launch day ${tag}` });
  await expect(stream).toBeVisible();
  await expect(kid.getByText(`Ask an astronaut ${tag}`)).toBeVisible();
  await expectNoA11yViolations(kid);
  await stream.getByRole('button', { name: 'Ask to watch' }).click();
  await expect(stream.getByRole('button', { name: 'Asked' })).toBeDisabled();
  await kid.getByRole('button', { name: 'Ask for all live streams' }).click();
  await expect(kid.getByRole('button', { name: 'Asked for all live streams' })).toBeDisabled();

  // The parent answers the stream's request with all live streams, for
  // the kid who asked. ("Allow this stream" looks the video up on YouTube,
  // which this test server never reaches; tests/test_youtube_live_requests.py
  // covers it.)
  await page.goto('integrations/youtube');
  const waiting = page.getByRole('list', { name: 'Waiting for you' }).getByRole('listitem');
  const streamRow = waiting.filter({ hasText: `Launch day ${tag}` });
  await expect(streamRow.getByText('Live now')).toBeVisible();
  await streamRow.getByRole('button', { name: /^More about/ }).click();
  await expect(streamRow.getByLabel('Allow this stream')).toBeChecked();
  await expectNoA11yViolations(page);
  await streamRow.getByLabel(`Allow live streams from Live ${tag}`).check();
  await expect(streamRow.getByText(/Turns live streams on for Watch Kid only/)).toBeVisible();
  await streamRow.getByRole('button', { name: 'Allow', exact: true }).click();
  await expect(streamRow).toBeHidden();

  // The request for all of them offers only that answer.
  const allRow = waiting.filter({ hasText: `Live ${tag}` });
  await expect(allRow.getByText(/All live streams from the channel/)).toBeVisible();
  await allRow.getByRole('button', { name: /^More about/ }).click();
  await expect(allRow.getByLabel('Allow this stream')).toHaveCount(0);
  await expect(allRow.getByLabel(`Allow live streams from Live ${tag}`)).toBeChecked();
  await allRow.getByRole('button', { name: 'Allow', exact: true }).click();
  await expect(allRow).toBeHidden();
  await page.getByRole('tab', { name: 'Channels and videos' }).click();
  // By name: repeated runs leave their channels in the list.
  await page.getByRole('searchbox', { name: 'Find' }).fill(tag);
  await expect(
    page.getByRole('list', { name: 'Approved' }).getByText(/Live streams on for Watch Kid\./),
  ).toBeVisible();
  await expectNoA11yViolations(page);

  // The kid now sees both streams on the channel, with no note.
  await kid.goto('/watch');
  await kid.getByRole('button', { name: `Live ${tag}`, exact: true }).click();
  await expect(kid.getByText('Live and coming up')).toBeVisible();
  await expect(kid.getByText('Live streams are off for this channel.')).toBeHidden();
  await kidContext.close();

  // And the kid's own page says why.
  const users = (await (await page.request.get('/api/v1/users')).json()) as {
    items: { id: number; name: string }[];
  };
  const watchKid = users.items.find((u) => u.name === 'Watch Kid');
  await page.goto(`users/${String(watchKid?.id)}?tab=sites`);
  await page.getByRole('button', { name: 'Change: YouTube' }).click();
  const channels = page.getByRole('table', { name: 'YouTube live streams' });
  await expect(channels.getByRole('row', { name: new RegExp(`Live ${tag}`) })).toContainText(
    'On for Watch Kid',
  );
  await expectNoA11yViolations(page);
});
