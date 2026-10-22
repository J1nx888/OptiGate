import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, type TestInfo } from '@playwright/test';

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
  what: 'report' | 'old-device' | 'kids' | 'news' | 'approved',
  tag: string,
) {
  const resp = await page.request.post(`/e2e-only/seed/${what}`, { data: { tag } });
  expect(resp.ok(), await resp.text()).toBeTruthy();
}
