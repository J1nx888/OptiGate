import AxeBuilder from '@axe-core/playwright';
import { expect, type Locator, type Page, type TestInfo } from '@playwright/test';

/** e2e-only test credentials; dashboard/e2e_server.py bootstraps them. */
export const E2E_USER = 'admin';
export const E2E_PASSWORD = 'e2e-password-123';

/** WCAG 2.1 A/AA violations on the current page must be zero. */
export async function expectNoA11yViolations(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  // Name the offending elements too, so a failure says what to fix.
  expect(
    results.violations.map(
      (v) =>
        `${v.id}: ${v.help} -- ${v.nodes
          .map((n) => `${n.target.join(' ')} (${n.failureSummary?.split('\n').slice(-1)[0] ?? ''})`)
          .join('; ')}`,
    ),
  ).toEqual([]);
}

/** A label for whatever one attempt of a test creates: the project's name
 *  plus six random digits. Desktop and phone share one database, and so do
 *  a failed attempt and its retry, so a fixed name made every retry fail on
 *  "already exists" (internal #161). It goes into usernames, domains and regular
 *  expressions; digits only, so a spec's text search (say "po") can never
 *  match the random part by accident. */
export function runTag(testInfo: TestInfo): string {
  const digits = Math.floor(Math.random() * 1_000_000);
  return `${testInfo.project.name}${String(digits).padStart(6, '0')}`;
}

/** Call the API as the signed-in admin (to seed data), with the CSRF token. */
export async function apiPost(page: Page, path: string, body: unknown): Promise<unknown> {
  const session = (await (await page.request.get('/api/v1/auth/session')).json()) as {
    csrf_token: string;
  };
  const resp = await page.request.post(`/api/v1${path}`, {
    data: body,
    headers: { 'X-CSRF-Token': session.csrf_token },
  });
  expect(resp.ok(), await resp.text()).toBeTruthy();
  return resp.json();
}

/** Rows the API can't create (see dashboard/e2e_server.py), made under this
 *  attempt's label. */
export async function seed(
  page: Page,
  what:
    'report' | 'old-device' | 'kids' | 'news' | 'approved' | 'live' | 'photo' | 'words' | 'home',
  tag: string,
) {
  const resp = await page.request.post(`/e2e-only/seed/${what}`, { data: { tag } });
  expect(resp.ok(), await resp.text()).toBeTruthy();
}

/** Open one of the folding groups on a managed phone's page (internal #684). */
export async function openGroup(page: Page, name: string) {
  const header = page.getByRole('button', { name: new RegExp(`^${name}`) });
  await header.click();
  await expect(header).toHaveAttribute('aria-expanded', 'true');
  // Its text turns visible a few frames after its buttons do; axe would see them without names.
  await expect
    .poll(() => page.evaluate(() => document.getAnimations().length), { message: `${name} opens` })
    .toBe(0);
}

/** The device page of the phone a seed made for this run. */
export async function openSeededPhone(page: Page, tag: string) {
  const { items } = (await (
    await page.request.get(`/api/v1/devices?q=${encodeURIComponent(`E2E phone ${tag}`)}`)
  ).json()) as { items: { id: number; label: string }[] };
  const phone = items.find((device) => device.label === `E2E phone ${tag}`);
  if (!phone) throw new Error('the seeded phone is missing');
  await page.goto(`devices/${String(phone.id)}`);
}

/** The menu, opened first on a phone, where it is under More. */
export async function openMenu(page: Page, isMobile: boolean): Promise<Locator> {
  if (isMobile) {
    await page
      .getByRole('navigation', { name: 'Quick navigation' })
      .getByRole('button', { name: /^More/ })
      .click();
  }
  return page.getByRole('navigation', { name: 'Main navigation' });
}
