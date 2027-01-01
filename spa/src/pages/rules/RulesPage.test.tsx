import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { RuleFold } from './RuleFold';
import { RulesPage } from './RulesPage';
import { RulesRedirect } from './RulesRedirect';
import type { RulesTab } from './sections';

/** The elements a link scrolled to, by id. */
const scrolledTo: string[] = [];

beforeEach(() => {
  scrolledTo.length = 0;
  Element.prototype.scrollIntoView = function scroll(this: Element) {
    scrolledTo.push(this.id);
  };
  const waiting = () => new Promise<never>(() => undefined);
  server.use(
    http.get('/api/v1/schedules', () =>
      HttpResponse.json({
        items: [],
        household_time_zone: 'America/New_York',
        coverage_gaps: [],
        active_overrides: [],
      }),
    ),
    http.get('/api/v1/holidays', () =>
      HttpResponse.json({ items: [], today: '2026-10-13', max_days: 366 }),
    ),
    // The other tabs' own tests cover what they load.
    http.get('/api/v1/*', waiting),
  );
});

afterEach(() => {
  // jsdom has none of its own.
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

const OLD_ADDRESSES: [string, RulesTab][] = [
  ['/schedules', 'schedules'],
  ['/categories', 'categories'],
  ['/domains', 'sites'],
  ['/settings/filtering', 'filters'],
];

const show = (address: string) =>
  renderWithRouter(
    [
      { path: '/rules', element: <RulesPage /> },
      ...OLD_ADDRESSES.map(([path, tab]) => ({ path, element: <RulesRedirect tab={tab} /> })),
    ],
    address,
  );

describe('RulesPage', () => {
  it('has one tab for each kind of rule, Schedules first', () => {
    show('/rules');
    const tabs = within(screen.getByRole('tablist', { name: 'Rules' })).getAllByRole('tab');
    expect(tabs.map((tab) => tab.textContent)).toEqual([
      'Schedules',
      'Categories',
      'Sites',
      'Filters',
    ]);
    expect(screen.getByRole('tab', { name: 'Schedules' })).toHaveAttribute('aria-selected', 'true');
  });

  it.each(['#find-in-categories', '#category-catalog'])(
    'answers on Categories when a site is looked up on a page %s opened',
    async (hash) => {
      server.use(
        http.get('/api/v1/categories/lookup', () =>
          HttpResponse.json({ domain: 'games.example', results: [] }),
        ),
        http.get('/api/v1/categories', () =>
          HttpResponse.json({
            items: [],
            max_scoped: 5000,
            catalog: [],
            show_region_specific: false,
          }),
        ),
      );
      const { router } = show(`/rules${hash}`);
      const header = await screen.findByRole('button', { name: /^Find a site in the categories/ });
      if (header.getAttribute('aria-expanded') === 'false') await userEvent.click(header);
      const lookup = within(screen.getByRole('search', { name: 'Find a site in the categories' }));
      await userEvent.type(lookup.getByRole('textbox', { name: 'Site' }), 'games.example');
      await userEvent.click(lookup.getByRole('button', { name: 'Search' }));

      await waitFor(() => {
        expect(router.state.location.search).toBe('?tab=categories&domain=games.example');
      });
      expect(screen.getByRole('tab', { name: 'Categories' })).toHaveAttribute(
        'aria-selected',
        'true',
      );
      expect(await screen.findByText(/^No category lists/)).toBeVisible();
    },
  );

  it.each([
    ['/schedules', '?tab=schedules', 'Schedules'],
    ['/categories?domain=games.example', '?domain=games.example&tab=categories', 'Categories'],
    ['/domains?q=video&page=2', '?q=video&page=2&tab=sites', 'Sites'],
    ['/domains?target=user%3A5', '?target=user%3A5&tab=sites', 'Sites'],
    ['/settings/filtering', '?tab=filters', 'Filters'],
  ])('the old address %s opens its tab with its query', async (address, search, name) => {
    const { router } = show(address);
    expect(await screen.findByRole('tab', { name })).toHaveAttribute('aria-selected', 'true');
    expect(router.state.location.pathname).toBe('/rules');
    expect(router.state.location.search).toBe(search);
  });

  it('an old address keeps its anchor, which unfolds the section it names', async () => {
    const { router } = show('/schedules#holidays');
    const holidays = await screen.findByRole('button', { name: /^Holidays/ });
    await waitFor(() => {
      expect(holidays).toHaveAttribute('aria-expanded', 'true');
    });
    expect(router.state.location.hash).toBe('#holidays');
    expect(scrolledTo).toContain('holidays');
  });

  it('an anchor alone opens the tab its section is in', () => {
    show('/rules#dns-resolver');
    expect(screen.getByRole('tab', { name: 'Filters' })).toHaveAttribute('aria-selected', 'true');
  });
});

describe('RuleFold', () => {
  it('stays folded, saying how it stands, until it is opened', async () => {
    renderWithRouter([
      {
        path: '/',
        element: (
          <RuleFold section="services" title="Services" summary="2 of 80 on">
            <p>The services</p>
          </RuleFold>
        ),
      },
    ]);
    const header = screen.getByRole('button', { name: /^Services/ });
    expect(header).toHaveTextContent('2 of 80 on');
    expect(header).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(header);
    expect(header).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('The services')).toBeVisible();
  });
});
