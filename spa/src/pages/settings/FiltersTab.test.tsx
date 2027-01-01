import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import { CatalogCard } from '@/pages/categories/CatalogCard';
import { findFold, fold, unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { FiltersTab } from './FiltersTab';
import { CLOUDFLARE, notice, QUAD9, QUAD9_SECOND, serveSettings, settings } from './testSettings';

const renderFilters = () => renderPage(<FiltersTab />);

beforeEach(unfoldAll);

describe('FiltersTab', () => {
  it('safesearch engines: editable with the switch off, saved in table order', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderFilters();

    const filtering = await findFold('Safe search');
    expect(
      filtering.getByRole('checkbox', { name: "Use safe search and YouTube's Restricted Mode" }),
    ).not.toBeChecked();
    const bing = filtering.getByRole('checkbox', { name: 'Bing' });
    expect(bing).toBeEnabled();
    await user.click(bing);
    await user.click(filtering.getByRole('checkbox', { name: 'Google' }));
    await user.click(filtering.getByRole('checkbox', { name: 'Google' }));
    await user.click(filtering.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(writes).toHaveLength(1);
    });
    expect(writes[0]).toEqual([
      'PUT /settings/filtering',
      {
        safesearch_enabled: false,
        safesearch_engines: ['google', 'bing'],
      },
    ]);
  });

  it('safesearch engines: none readable, so the card says so and saves without a choice', async () => {
    const base = settings();
    const writes = serveSettings({
      ...base,
      filtering: { ...base.filtering, safesearch_engines: [] },
    });
    const user = userEvent.setup();
    renderFilters();

    const filtering = await findFold('Safe search');
    expect(filtering.getByText(/couldn't be read/)).toBeInTheDocument();
    await user.click(filtering.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(writes).toHaveLength(1);
    });
    expect(writes[0]).toEqual([
      'PUT /settings/filtering',
      {
        safesearch_enabled: false,
      },
    ]);
  });

  const engine = (id: string, label: string, enabled: boolean) => ({ id, label, enabled });
  const COVERED = [engine('google', 'Google', true), engine('bing', 'Bing', true)];
  const LEFT_OUT = [engine('google', 'Google', false), engine('bing', 'Bing', true)];
  const NONE = [engine('google', 'Google', false), engine('bing', 'Bing', false)];

  it.each([
    ['every engine ticked', true, [], COVERED, 'On'],
    ['a child with their own choice', true, ['Dana'], COVERED, 'On, except for Dana'],
    ['an engine left out', true, [], LEFT_OUT, 'On. Not covered: Google'],
    [
      'an engine left out and a child with their own choice',
      true,
      ['Dana'],
      LEFT_OUT,
      'On, except for Dana. Not covered: Google',
    ],
    ['no engine ticked', true, [], NONE, 'On. It does nothing: no search engine is ticked'],
    ['engines nobody can read', true, [], [], 'On'],
    ['off for everyone', false, [], NONE, 'Off'],
    [
      'off, but on for a child',
      false,
      ['Dana'],
      LEFT_OUT,
      'Off, except for Dana. Not covered: Google',
    ],
  ])('the folded safe search with %s', async (_case, enabled, exceptions, engines, words) => {
    const base = settings();
    serveSettings({
      ...base,
      filtering: {
        ...base.filtering,
        safesearch_enabled: enabled,
        safesearch_exceptions: exceptions,
        safesearch_engines: engines,
      },
    });
    renderFilters();
    expect(await screen.findByRole('button', { name: /^Safe search/ })).toHaveTextContent(
      new RegExp(`^Safe search${words}$`),
    );
  });

  it('what a blocked site shows saves alone', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderFilters();
    const blocked = await findFold('When a site is blocked');
    await user.click(blocked.getByRole('combobox', { name: 'What the child sees' }));
    await user.click(await screen.findByRole('option', { name: /^A page that says/ }));
    await user.click(blocked.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([['PUT /settings/filtering', { block_page_mode: 'redirect' }]]);
    });
  });

  it('saving safe search keeps what is typed in another part', async () => {
    const base = settings();
    let safesearch = false;
    serveSettings();
    server.use(
      http.get('/api/v1/settings', () =>
        HttpResponse.json({
          ...base,
          filtering: { ...base.filtering, safesearch_enabled: safesearch },
        }),
      ),
      http.put('/api/v1/settings/filtering', () => {
        safesearch = true;
        return notice('settings.saved', 'Saved.');
      }),
    );
    const user = userEvent.setup();
    renderFilters();
    const name = 'Exceptions (one name per line)';
    const protections = await findFold('DNS protections');
    await user.type(protections.getByRole('textbox', { name }), 'home.arpa');

    const filtering = fold('Safe search');
    await user.click(
      filtering.getByRole('checkbox', { name: "Use safe search and YouTube's Restricted Mode" }),
    );
    await user.click(filtering.getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('button', { name: /^Safe search\s*On/ })).toBeInTheDocument();
    expect(fold('DNS protections').getByRole('textbox', { name })).toHaveValue('home.arpa');
  });

  it('protections: both switches and one exception per line, trimmed', async () => {
    const writes = serveSettings(
      settings({
        protections: { aaaa_filter: true, rebinding: true, rebinding_allowed: ['plex.direct'] },
      }),
    );
    const user = userEvent.setup();
    renderFilters();
    const protections = await findFold('DNS protections');
    const exceptions = protections.getByRole('textbox', { name: 'Exceptions (one name per line)' });
    expect(exceptions).toHaveValue('plex.direct');

    await user.click(
      protections.getByRole('checkbox', { name: 'Withhold IPv6 addresses from filtered devices' }),
    );
    await user.type(exceptions, '{Enter}{Enter}  Home.Arpa  ');
    await user.click(protections.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(writes).toHaveLength(1);
    });
    expect(writes).toEqual([
      [
        'PUT /settings/protections',
        { aaaa_filter: false, rebinding: true, rebinding_allowed: ['plex.direct', 'Home.Arpa'] },
      ],
    ]);
  });

  it('protections: a refused exception is shown under the exceptions box', async () => {
    serveSettings();
    server.use(
      http.put('/api/v1/settings/protections', () =>
        HttpResponse.json(
          {
            error: {
              code: 'settings.protections.bad_suffix',
              text: "*.plex.direct isn't a domain name. Enter names like plex.direct, one per line, without * or http://.",
              params: { value: '*.plex.direct' },
              field: 'rebinding_allowed',
            },
          },
          { status: 400 },
        ),
      ),
    );
    const user = userEvent.setup();
    renderFilters();
    const protections = await findFold('DNS protections');
    await user.click(protections.getByRole('button', { name: 'Save' }));
    expect(
      await protections.findByText(
        "*.plex.direct isn't a domain name. Enter names like plex.direct, one per line, without * or http://.",
      ),
    ).toBeInTheDocument();
    expect(
      protections.getByRole('textbox', { name: 'Exceptions (one name per line)' }),
    ).toHaveAttribute('aria-invalid', 'true');
  });

  it('resolver: a preset sends its own forwarders; recursion keeps the saved ones', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderFilters();
    const resolver = await findFold('DNS resolver');
    expect(resolver.getByRole('combobox', { name: 'Provider' })).toHaveTextContent(
      'Quad9 (DNS-over-HTTPS)',
    );

    await user.click(resolver.getByRole('combobox', { name: 'Provider' }));
    await user.click(await screen.findByRole('option', { name: 'Cloudflare (DNS-over-HTTPS)' }));
    const backups = within(resolver.getByRole('group', { name: 'Backup DNS servers' }));
    expect(backups.queryByRole('checkbox', { name: 'Cloudflare (DNS-over-HTTPS)' })).toBeNull();
    expect(backups.getByRole('checkbox', { name: 'Quad9 (DNS-over-HTTPS)' })).not.toBeChecked();
    await user.click(resolver.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toHaveLength(1);
    });

    await user.click(resolver.getByRole('combobox', { name: 'Upstream' }));
    await user.click(
      await screen.findByRole('option', { name: 'Resolve directly from the root servers' }),
    );
    await user.click(resolver.getByRole('checkbox', { name: 'Validate DNSSEC signatures' }));
    await user.click(resolver.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toHaveLength(2);
    });

    expect(writes).toEqual([
      [
        'PUT /settings/resolver',
        {
          mode: 'forward',
          forwarders: CLOUDFLARE,
          protocol: 'Https',
          dnssec_validation: true,
          backup: ['google'],
        },
      ],
      [
        'PUT /settings/resolver',
        {
          mode: 'recursive',
          forwarders: [QUAD9],
          protocol: 'Https',
          dnssec_validation: false,
          backup: ['cloudflare', 'google'],
        },
      ],
    ]);
  });

  it('resolver: the backups show ticked and one can be unticked', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderFilters();
    const resolver = await findFold('DNS resolver');
    const backups = within(resolver.getByRole('group', { name: 'Backup DNS servers' }));
    expect(
      backups.getByRole('checkbox', { name: 'Google Public DNS (DNS-over-HTTPS)' }),
    ).toBeChecked();
    expect(backups.getByRole('checkbox', { name: 'Cloudflare (DNS-over-HTTPS)' })).toBeChecked();
    expect(backups.queryByRole('checkbox', { name: 'Quad9 (DNS-over-HTTPS)' })).toBeNull();

    await user.click(backups.getByRole('checkbox', { name: 'Google Public DNS (DNS-over-HTTPS)' }));
    await user.click(resolver.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(writes).toEqual([
        [
          'PUT /settings/resolver',
          {
            mode: 'forward',
            forwarders: [QUAD9, QUAD9_SECOND],
            protocol: 'Https',
            dnssec_validation: true,
            backup: ['cloudflare'],
          },
        ],
      ]);
    });
  });

  it('resolver: custom forwarders go one per line with their protocol; a refusal lands under them', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderFilters();
    const resolver = await findFold('DNS resolver');
    await user.click(resolver.getByRole('combobox', { name: 'Provider' }));
    await user.click(await screen.findByRole('option', { name: 'Custom' }));
    const servers = resolver.getByRole('textbox', { name: 'DNS servers, one per line' });
    await user.type(
      servers,
      ' tls://dns.quad9.net:853 (9.9.9.9) {Enter}{Enter}tls://dns.quad9.net:853 (149.112.112.112)',
    );
    await user.click(resolver.getByRole('combobox', { name: 'Protocol' }));
    await user.click(await screen.findByRole('option', { name: 'DNS-over-TLS' }));
    await user.click(resolver.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([
        [
          'PUT /settings/resolver',
          {
            mode: 'forward',
            forwarders: [
              'tls://dns.quad9.net:853 (9.9.9.9)',
              'tls://dns.quad9.net:853 (149.112.112.112)',
            ],
            protocol: 'Tls',
            dnssec_validation: true,
            backup: ['cloudflare', 'google'],
          },
        ],
      ]);
    });

    server.use(
      http.put('/api/v1/settings/resolver', () =>
        HttpResponse.json(
          {
            error: {
              code: 'settings.resolver.bad_forwarder',
              text: "nope isn't a DNS server address OptiGate accepts for this protocol.",
              params: { value: 'nope' },
              field: 'forwarders',
            },
          },
          { status: 400 },
        ),
      ),
    );
    await user.clear(servers);
    await user.type(servers, 'nope');
    await user.click(resolver.getByRole('button', { name: 'Save' }));
    expect(
      await resolver.findByText(
        "nope isn't a DNS server address OptiGate accepts for this protocol.",
      ),
    ).toBeInTheDocument();
    expect(servers).toHaveAttribute('aria-invalid', 'true');
  });

  it('the ready-made lists save their own choice alone', async () => {
    const writes = serveSettings();
    const user = userEvent.setup();
    renderPage(<CatalogCard />);
    const catalog = await findFold('Ready-made lists');
    await user.click(await catalog.findByRole('checkbox', { name: /for one region/ }));
    await user.click(catalog.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['PUT /settings/category-catalog', { show_region_specific_categories: true }],
      ]);
    });
  });
});
