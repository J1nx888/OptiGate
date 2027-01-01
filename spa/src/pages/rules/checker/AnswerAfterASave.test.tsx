import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type { SiteCheck } from '@/api/endpoints/siteCheck';
import { serveSettings } from '@/pages/settings/testSettings';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { RulesPage } from '../RulesPage';
import type { RulesTab } from '../sections';
import { findFold, unfoldAll } from '../testFolds';

const RULES = {
  id: 7,
  name: 'Custom rules',
  builtin: true,
  enabled: true,
  allowlist: false,
  rules_text: '||mine.example^',
};

/** Serves every tab, and the check; returns how often it was asked. */
function serve() {
  const checks = { asked: 0, saves: 0 };
  const save = () => {
    checks.saves += 1;
    return HttpResponse.json({
      notice: { code: 'x', text: 'Saved.', params: {}, level: 'success' },
    });
  };
  serveSettings();
  server.use(
    http.get('/api/v1/meta', () => HttpResponse.json({ household_time_zone: 'America/New_York' })),
    http.get('/api/v1/lookups/entities', () =>
      HttpResponse.json({
        users: [{ id: 5, label: 'Ava', username: 'ava' }],
        groups: [],
        devices: [],
      }),
    ),
    http.get('/api/v1/site-check', () => {
      checks.asked += 1;
      return HttpResponse.json({
        host: 'games.example',
        person: { id: 5, name: 'Ava' },
        enforced: true,
        answers: [
          {
            devices: ['Tablet'],
            verdict: 'allowed',
            unsure: null,
            cause: null,
            until: null,
            inside: null,
            service: null,
            rule: null,
            allow: null,
          },
        ],
      } satisfies SiteCheck);
    }),
    http.get('/api/v1/schedules', () =>
      HttpResponse.json({
        items: [],
        household_time_zone: 'America/New_York',
        coverage_gaps: [],
        active_overrides: [
          {
            id: 7,
            schedule_name: 'School',
            target_label: 'Ava',
            target_kind: 'user',
            expires_at: '2026-10-01T20:00:00Z',
          },
        ],
      }),
    ),
    http.get('/api/v1/holidays', () =>
      HttpResponse.json({ items: [], today: '2026-10-13', max_days: 366 }),
    ),
    http.get('/api/v1/categories', () =>
      HttpResponse.json({ items: [], max_scoped: 5000, catalog: [], show_region_specific: false }),
    ),
    http.get('/api/v1/blocked-services', () => new Promise<never>(() => undefined)),
    http.get('/api/v1/domains', () =>
      HttpResponse.json({
        items: [],
        page: { page: 1, per_page: 25, total: 0, total_pages: 1, per_page_options: [25] },
        filter: null,
        any_exist: false,
        any_rules: false,
      }),
    ),
    http.get('/api/v1/filter-lists/rules', () =>
      HttpResponse.json({ items: [RULES], max_kib: 2048, max_lines: 50000 }),
    ),
    http.delete('/api/v1/schedule-overrides/7', save),
    http.post('/api/v1/categories', save),
    http.post('/api/v1/domains', save),
    http.put('/api/v1/settings/filtering', save),
    http.post('/api/v1/filter-lists/update', save),
    http.put('/api/v1/filter-lists/7/rules', save),
  );
  return checks;
}

const answer = () => screen.queryByRole('region', { name: 'Answer' });
const theForm = () => within(screen.getByRole('form', { name: 'Can they open it?' }));
const pressCheck = () => userEvent.click(theForm().getByRole('button', { name: 'Check' }));

async function checkASite(tab: RulesTab) {
  const checks = serve();
  renderWithRouter([{ path: '/rules', element: <RulesPage /> }], `/rules?tab=${tab}`);
  await screen.findByRole('form', { name: 'Can they open it?' });
  await userEvent.type(theForm().getByRole('textbox', { name: 'Site' }), 'games.example');
  await pressCheck();
  await waitFor(() => {
    expect(answer()).toBeInTheDocument();
  });
  expect(checks.asked).toBe(1);
  return checks;
}

beforeEach(unfoldAll);

const addNamed = (title: string, field: string, submit: string) => async () => {
  await userEvent.click(await screen.findByRole('button', { name: title }));
  const form = within(screen.getByRole('form', { name: title }));
  await userEvent.type(form.getByLabelText(field), 'games.example');
  await userEvent.click(form.getByRole('button', { name: submit }));
};

describe('the answer after a save on the page', () => {
  it.each<[RulesTab, () => Promise<void>]>([
    ['schedules', async () => userEvent.click(await screen.findByRole('button', { name: 'Stop' }))],
    ['categories', addNamed('Add a category', 'Name', 'Add category')],
    ['sites', addNamed('Add a site', 'Site', 'Add site')],
  ])('is asked for again after one on %s', async (tab, save) => {
    const checks = await checkASite(tab);
    await save();
    await waitFor(() => {
      expect(checks).toEqual({ asked: 2, saves: 1 });
    });
    expect(answer()).toBeInTheDocument();
  });

  it.each<[string, () => Promise<void>]>([
    [
      'When a site is blocked',
      async () => {
        const card = await findFold('When a site is blocked');
        await userEvent.click(card.getByRole('combobox', { name: 'What the child sees' }));
        await userEvent.click(await screen.findByRole('option', { name: /^A page that says/ }));
        await userEvent.click(card.getByRole('button', { name: 'Save' }));
      },
    ],
    [
      'Ads and trackers',
      async () => {
        const card = await findFold('Ads and trackers');
        await userEvent.click(await card.findByRole('button', { name: /Update/ }));
      },
    ],
    [
      'Your own rules',
      async () => {
        const card = await findFold('Your own rules');
        await userEvent.type(await card.findByRole('textbox'), '#');
        await userEvent.click(card.getByRole('button', { name: /^Save/ }));
      },
    ],
  ])('is taken away after one on Filters (%s), until it is asked for', async (_part, save) => {
    const checks = await checkASite('filters');
    await save();
    await waitFor(() => {
      expect(answer()).not.toBeInTheDocument();
    });
    expect(checks).toEqual({ asked: 1, saves: 1 });

    await pressCheck();
    await waitFor(() => {
      expect(answer()).toBeInTheDocument();
    });
    expect(checks.asked).toBe(2);
  });
});
