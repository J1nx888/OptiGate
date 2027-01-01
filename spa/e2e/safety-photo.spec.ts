import { expect, type Locator, test } from '@playwright/test';

import { expectNoA11yViolations, openGroup, openSeededPhone, runTag, seed } from './helpers';

const PHOTO_PATH = /\/managed\/safety\/alerts\/\d+\/photo$/;

/** The colours in the middle of a canvas's four quarters, read from what the browser really drew. */
async function quarters(canvas: Locator): Promise<string[]> {
  return canvas.evaluate((element) => {
    const drawn = element as HTMLCanvasElement;
    const context = drawn.getContext('2d');
    if (!context) throw new Error('no canvas');
    return [
      [0.25, 0.25],
      [0.75, 0.25],
      [0.25, 0.75],
      [0.75, 0.75],
    ].map(([x = 0, y = 0]) =>
      Array.from(
        context.getImageData(Math.floor(drawn.width * x), Math.floor(drawn.height * y), 1, 1).data,
      )
        .slice(0, 3)
        .join(','),
    );
  });
}

// Rows and a made-up picture come from dashboard/e2e_server.py's seed_photo().
// The stored picture is red, green / blue, white, and its rotation is 6: a
// quarter turn clockwise, so it must be seen as blue, red / white, green.
test('safety photo: shown only when asked, turned, kept nowhere, deleted', async ({
  page,
}, testInfo) => {
  const tag = runTag(testInfo);
  const requests: string[] = [];
  const blocked: string[] = [];
  page.on('request', (request) => {
    if (PHOTO_PATH.test(new URL(request.url()).pathname)) requests.push(request.method());
  });
  page.on('console', (message) => {
    if (message.text().includes('Content Security Policy')) blocked.push(message.text());
  });

  await page.goto('no-such-page');
  await seed(page, 'photo', tag);
  await openSeededPhone(page, tag);

  const alerts = page.locator('#safety-alerts');
  const row = (text: string) => alerts.getByRole('listitem').filter({ hasText: text });
  const opened = alerts.getByRole('region');

  // The sexual path and violence: text, and nothing to show.
  for (const text of ['Possible sexual content', 'Possible violence']) {
    await row(text).getByRole('button', { name: 'Open' }).click();
    await expect(opened).toBeVisible();
    await expect(opened.getByRole('button', { name: 'Show the picture' })).toHaveCount(0);
    await expect(opened.locator('img, video, canvas')).toHaveCount(0);
    await row(text).getByRole('button', { name: 'Close' }).click();
    await expect(opened).toHaveCount(0);
  }

  await row('Possible weapons').getByRole('button', { name: 'Open' }).click();
  await expect(opened.getByRole('button', { name: 'Show the picture' })).toBeVisible();
  expect(requests).toEqual([]);

  const answered = page.waitForResponse((response) =>
    PHOTO_PATH.test(new URL(response.url()).pathname),
  );
  await opened.getByRole('button', { name: 'Show the picture' }).click();
  const headers = (await answered).headers();
  expect(headers['cache-control']).toBe('no-store');
  const canvas = opened.locator('canvas');
  await expect(canvas).toBeVisible();
  await expect(canvas).toHaveAttribute('width', '20');
  await expect(canvas).toHaveAttribute('height', '40');
  expect(await quarters(canvas)).toEqual(['0,0,255', '255,0,0', '255,255,255', '0,255,0']);
  expect(requests).toEqual(['POST']);
  expect(blocked).toEqual([]);
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('photo.png') });

  // Nothing of it stays in the browser once the alert is closed.
  await row('Possible weapons').getByRole('button', { name: 'Close' }).click();
  await expect(page.locator('canvas')).toHaveCount(0);
  expect(await page.evaluate(async () => (await caches.keys()).length)).toBe(0);

  // A mark alone keeps it, and says so.
  await row('Possible weapons').getByRole('button', { name: 'Open' }).click();
  await opened.getByRole('button', { name: 'We talked about it' }).click();
  const still = page.getByRole('dialog', { name: 'The picture is still on this box' });
  await expect(still).toBeVisible();
  await expectNoA11yViolations(page);
  await page.screenshot({ path: testInfo.outputPath('still-here.png') });
  await still.getByRole('button', { name: 'Keep it' }).click();
  await expect(opened.getByRole('button', { name: 'Show the picture' })).toBeVisible();
  await expect(
    row('Possible weapons').getByText('Picture or video still on this box'),
  ).toBeVisible();

  await opened.getByRole('button', { name: 'Reviewed, delete now' }).click();
  const question = page.getByRole('dialog', { name: 'Delete this picture?' });
  await question.getByRole('button', { name: 'Reviewed, delete now' }).click();

  // Handled and without its picture, it is folded away, and cleared only once confirmed.
  await expect(alerts.getByText(/Possible weapons/)).toHaveCount(0);
  expect(requests).toEqual(['POST', 'DELETE']);
  await openGroup(page, 'Safety scanning');
  await page.getByRole('button', { name: 'Show 1 handled alert' }).click();
  await expect(page.locator('#safety').getByText(/Possible weapons/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('handled.png') });
  await page.getByRole('button', { name: 'Clear handled alerts' }).click();
  const clear = page.getByRole('dialog', { name: 'Delete 1 handled alert?' });
  await expect(clear).toBeVisible();
  await expectNoA11yViolations(page);
  await clear.getByRole('button', { name: 'Delete them' }).click();
  await expect(page.getByRole('button', { name: /handled/ })).toHaveCount(0);

  // One of possible sexual content: the question says to keep it for a report.
  await row('Possible sexual content').getByRole('button', { name: 'Open' }).click();
  await opened.getByRole('button', { name: 'Delete this alert' }).click();
  const one = page.getByRole('dialog', { name: 'Delete this alert?' });
  await expect(one.getByText(/NCMEC/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('delete-one.png') });
  await one.getByRole('button', { name: 'Delete it' }).click();
  await expect(alerts.getByText(/Possible sexual content/)).toHaveCount(0);
  await expect(alerts.getByText(/Possible violence/)).toBeVisible();

  // All of it is in Events, by name.
  await page.goto('events');
  await expect(
    page.getByText(/looked at the photo of safety alert \d+ on E2E phone/).first(),
  ).toBeVisible();
  await expect(
    page.getByText(/deleted the photo of safety alert \d+ on E2E phone/).first(),
  ).toBeVisible();
  await expect(
    page.getByText(/cleared 1 handled safety alert\(s\) of E2E phone/).first(),
  ).toBeVisible();
  await expect(page.getByText(/deleted safety alert \d+ of E2E phone/).first()).toBeVisible();
});
