import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AllowlistEntryDetail, AllowlistGroupDetail } from '@/api/endpoints/allowlist';
import type { DomainDetail } from '@/api/endpoints/domains';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { AllowlistEntryPage, AllowlistGroupPage } from './AllowlistPages';
import { DomainDetailPage } from './DomainDetailPage';

const NOBODY = { is_global: false, user_ids: [], group_ids: [], device_ids: [] };
const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' } });

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
}

/** Where deleting goes. */
const RULES_PAGE = { path: '/rules', element: <p>rules page</p> };

/** Delete, and the question it asks. */
async function confirmDelete() {
  await userEvent.click(await screen.findByRole('button', { name: 'Delete' }));
  const dialog = await screen.findByRole('dialog');
  const question = dialog.textContent;
  await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
  return question;
}

type Router = ReturnType<typeof renderWithRouter>['router'];

/** Leaves the page and comes back once `change` has happened elsewhere. */
async function leaveAndReturn(router: Router, path: string, change: () => void) {
  await act(() => router.navigate('/rules'));
  change();
  await act(() => router.navigate(path));
}

function domain(over: Partial<DomainDetail['domain']> = {}): DomainDetail {
  return {
    domain: {
      id: 4,
      pattern: 'example\\.com',
      pattern_display: 'example.com',
      is_regex: false,
      mode: 'splice',
      is_global: false,
      note: 'N',
      kind: 'generic',
      protected: false,
      ...over,
    },
    access: NOBODY,
    paths: [],
  };
}

function renderDomain(body: DomainDetail | null, path = '/domains/4') {
  server.use(
    http.get('/api/v1/domains/4', () =>
      body
        ? HttpResponse.json(body)
        : HttpResponse.json(
            { error: { code: 'domains.not_found', text: 'That domain no longer exists.' } },
            { status: 404 },
          ),
    ),
  );
  return renderWithRouter(
    [{ path: '/domains/:domainId', element: <DomainDetailPage /> }, RULES_PAGE],
    path,
  );
}

describe('DomainDetailPage', () => {
  it('no paths card outside bump mode; mode + note saved with PATCH', async () => {
    const sent: unknown[] = [];
    server.use(
      http.patch('/api/v1/domains/4', async ({ request }) => {
        sent.push(await request.json());
        return ok('domains.update.done');
      }),
    );
    renderDomain(domain());
    await screen.findByRole('heading', { name: 'What is allowed' });
    expect(screen.queryByRole('heading', { name: /Allowed pages/ })).not.toBeInTheDocument();
    const mode = card('What is allowed');
    await userEvent.click(mode.getByRole('combobox', { name: 'What is allowed' }));
    await userEvent.click(
      await screen.findByRole('option', { name: 'Only some pages (checked by page)' }),
    );
    await userEvent.click(mode.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([{ mode: 'bump', note: 'N' }]);
    });
  });

  it('bump mode: paths table and the prefill_path suggestion', async () => {
    const added: unknown[] = [];
    const removed: string[] = [];
    server.use(
      http.post('/api/v1/domains/4/paths', async ({ request }) => {
        added.push(await request.json());
        return ok('domains.paths.add.done');
      }),
      http.delete('/api/v1/domain-paths/:id', ({ params }) => {
        removed.push(String(params.id));
        return ok('domains.paths.delete.done');
      }),
    );
    renderDomain(
      { ...domain({ mode: 'bump' }), paths: [{ id: 9, pattern: '^/comics' }] },
      '/domains/4?prefill_path=%2Fwatch',
    );
    await screen.findByRole('heading', { name: 'Allowed pages (1)' });
    const paths = card('Allowed pages (1)');
    expect(paths.getByText(/This is the page that was blocked/)).toBeInTheDocument();
    expect(paths.getByText(/^With no pages added, only the front page opens/)).toBeInTheDocument();
    expect(paths.getByLabelText('Page address')).toHaveValue('/watch');
    await userEvent.click(paths.getByRole('button', { name: 'Add page' }));
    await userEvent.click(
      within(paths.getByRole('row', { name: /comics/ })).getByRole('button', { name: 'Remove' }),
    );
    await waitFor(() => {
      expect(added).toEqual([{ path: '/watch' }]);
      expect(removed).toEqual(['9']);
    });
  });

  it('a site that is never checked says that picking people blocks nobody', async () => {
    renderDomain(domain({ mode: 'trusted' }));
    await screen.findByRole('heading', { name: 'Who it applies to' });
    expect(card('Who it applies to').getByText(/^This rule blocks nobody/)).toBeInTheDocument();
  });

  it('a protected domain links back to the Crunchyroll integration', async () => {
    renderDomain(domain({ protected: true }));
    expect(await screen.findByText(/Crunchyroll needs this site/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: '← Crunchyroll integration' })).toHaveAttribute(
      'href',
      '/integrations/crunchyroll',
    );
  });

  it('access is saved as a whole selection', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/domains/4/access', async ({ request }) => {
        sent.push(await request.json());
        return ok('domains.access.done');
      }),
    );
    renderDomain(domain());
    await screen.findByRole('heading', { name: 'Who it applies to' });
    const access = card('Who it applies to');
    await userEvent.click(access.getByRole('checkbox', { name: 'Everyone' }));
    await userEvent.click(access.getByRole('button', { name: 'Save access' }));
    await waitFor(() => {
      expect(sent).toEqual([{ access: { ...NOBODY, is_global: true } }]);
    });
  });

  it('delete asks first, then goes back to the Sites tab', async () => {
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/domains/:id', ({ params }) => {
        removed.push(String(params.id));
        return ok('domains.delete.done');
      }),
    );
    const { router } = renderDomain(domain());
    expect(await confirmDelete()).toContain('Delete example.com? This cannot be undone.');
    await waitFor(() => {
      expect(router.state.location.search).toBe('?tab=sites');
    });
    expect(removed).toEqual(['4']);
  });

  it('opened again after a change made elsewhere, the forms show what is stored now', async () => {
    const { router } = renderDomain(domain());
    await screen.findByRole('heading', { name: 'Who it applies to' });
    await leaveAndReturn(router, '/domains/4', () => {
      const changed = { ...domain({ note: 'New' }), access: { ...NOBODY, is_global: true } };
      server.use(http.get('/api/v1/domains/4', () => HttpResponse.json(changed)));
    });
    await waitFor(() => {
      expect(card('Who it applies to').getByRole('checkbox', { name: 'Everyone' })).toBeChecked();
    });
    expect(card('What is allowed').getByRole('textbox', { name: 'Note' })).toHaveValue('New');
  });

  it('a deleted domain says so with a link back (D14-2)', async () => {
    renderDomain(null);
    expect(await screen.findByText('That domain no longer exists.')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /All sites/ }).length).toBeGreaterThan(0);
  });
});

function entry(over: Partial<AllowlistEntryDetail> = {}): AllowlistEntryDetail {
  return {
    entry: {
      id: 6,
      pattern: 'a\\.example',
      pattern_display: 'a.example',
      is_regex: false,
      note: null,
    },
    group: null,
    all_groups: [{ id: 3, name: 'Messenger Kids' }],
    access: NOBODY,
    ...over,
  };
}

function renderEntry(body: AllowlistEntryDetail) {
  server.use(http.get('/api/v1/allowlist/6', () => HttpResponse.json(body)));
  return renderWithRouter(
    [{ path: '/allowlist/:allowlistId', element: <AllowlistEntryPage /> }, RULES_PAGE],
    '/allowlist/6',
  );
}

describe('AllowlistEntryPage', () => {
  it('delete warns that the site could get blocked again, then goes back to the Sites tab', async () => {
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/allowlist/:id', ({ params }) => {
        removed.push(String(params.id));
        return ok('allowlist.delete.done');
      }),
    );
    const { router } = renderEntry(entry());
    expect(await confirmDelete()).toContain('Delete a.example? It could get blocked again.');
    await waitFor(() => {
      expect(router.state.location.search).toBe('?tab=sites');
    });
    expect(removed).toEqual(['6']);
  });

  it('opened again after a change made elsewhere, the forms show what is stored now', async () => {
    const { router } = renderEntry(entry());
    await screen.findByRole('heading', { name: 'Who it applies to' });
    await leaveAndReturn(router, '/allowlist/6', () => {
      const changed = entry({
        entry: { ...entry().entry, note: 'New' },
        access: { ...NOBODY, is_global: true },
      });
      server.use(http.get('/api/v1/allowlist/6', () => HttpResponse.json(changed)));
    });
    await waitFor(() => {
      expect(card('Who it applies to').getByRole('checkbox', { name: 'Everyone' })).toBeChecked();
    });
    expect(card('Site and note').getByRole('textbox', { name: 'Note' })).toHaveValue('New');
  });

  it('saving the site keeps who was ticked and not saved yet', async () => {
    let pattern = 'a.example';
    renderEntry(entry());
    server.use(
      http.get('/api/v1/allowlist/6', () =>
        HttpResponse.json(
          entry({ entry: { ...entry().entry, pattern, pattern_display: pattern } }),
        ),
      ),
      http.patch('/api/v1/allowlist/6', () => {
        pattern = 'b.example';
        return ok('allowlist.update.done');
      }),
    );
    await screen.findByRole('heading', { name: 'Who it applies to' });
    const everyone = () => card('Who it applies to').getByRole('checkbox', { name: 'Everyone' });
    await userEvent.click(everyone());
    await userEvent.click(card('Site and note').getByRole('button', { name: 'Save' }));
    await screen.findByRole('heading', { name: /^b\.example/ });
    expect(everyone()).toBeChecked();
  });

  it('a grouped entry: "set by the group" instead of the selector; take it out', async () => {
    const calls: string[] = [];
    server.use(
      http.delete('/api/v1/allowlist/6/group', () => {
        calls.push('ungroup');
        return ok('allowlist.group.left');
      }),
    );
    renderEntry(entry({ group: { id: 3, name: 'Messenger Kids' } }));
    await screen.findByRole('heading', { name: 'Who it applies to' });
    const applies = card('Who it applies to');
    expect(applies.queryByRole('checkbox', { name: 'Everyone' })).not.toBeInTheDocument();
    expect(applies.getByRole('link', { name: 'open Messenger Kids' })).toHaveAttribute(
      'href',
      '/allowlist-groups/3?from=allowlist:6',
    );
    await userEvent.click(card('Group').getByRole('button', { name: 'Take out of the group' }));
    await waitFor(() => {
      expect(calls).toEqual(['ungroup']);
    });
  });

  it('an ungrouped entry: put it in a group; save pattern & note', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/allowlist/6/group', async ({ request }) => {
        sent.push(['group', await request.json()]);
        return ok('allowlist.group.joined');
      }),
      http.patch('/api/v1/allowlist/6', async ({ request }) => {
        sent.push(['update', await request.json()]);
        return ok('allowlist.update.done');
      }),
    );
    renderEntry(entry());
    await screen.findByRole('heading', { name: 'Group' });
    expect(
      card('Who it applies to').getByRole('checkbox', { name: 'Everyone' }),
    ).toBeInTheDocument();
    await userEvent.click(card('Group').getByRole('button', { name: 'Put in group' }));
    const pattern = card('Site and note');
    await userEvent.clear(pattern.getByLabelText('Site'));
    await userEvent.type(pattern.getByLabelText('Site'), 'b.example');
    await userEvent.click(pattern.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(sent).toEqual([
        ['group', { group_id: 3 }],
        ['update', { pattern: 'b.example', is_regex: false, note: '' }],
      ]);
    });
  });
});

describe('AllowlistGroupPage', () => {
  const group: AllowlistGroupDetail = {
    group: { id: 3, name: 'Messenger Kids' },
    access: NOBODY,
    members: [
      { id: 6, pattern: 'a\\.example', pattern_display: 'a.example', is_regex: false, note: null },
    ],
  };

  it('a rename conflict lands on the name field; members link back with from=', async () => {
    server.use(
      http.get('/api/v1/allowlist-groups/3', () => HttpResponse.json(group)),
      http.patch('/api/v1/allowlist-groups/3', () =>
        HttpResponse.json(
          {
            error: {
              code: 'allowlist_groups.rename.taken',
              text: "There's already a group called Other.",
              params: { name: 'Other' },
              field: 'name',
            },
          },
          { status: 409 },
        ),
      ),
    );
    renderWithRouter(
      [{ path: '/allowlist-groups/:groupId', element: <AllowlistGroupPage /> }],
      '/allowlist-groups/3',
    );
    await screen.findByRole('heading', { name: 'Name' });
    expect(
      screen.getByText(/1 site, always allowed except when the internet is off/),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole('row', { name: /a\.example/ })).getByRole('link', { name: 'Edit' }),
    ).toHaveAttribute('href', '/allowlist/6?from=allowlist_group:3');
    const name = card('Name');
    await userEvent.clear(name.getByRole('textbox', { name: 'Name' }));
    await userEvent.type(name.getByRole('textbox', { name: 'Name' }), 'other');
    await userEvent.click(name.getByRole('button', { name: 'Save' }));
    expect(await name.findByText("There's already a group called Other.")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove group and its 1 site' })).toBeInTheDocument();
  });

  it('opened again after a change made elsewhere, it shows who the group is for now', async () => {
    const serveGroup = (body: AllowlistGroupDetail) => {
      server.use(http.get('/api/v1/allowlist-groups/3', () => HttpResponse.json(body)));
    };
    serveGroup(group);
    const { router } = renderWithRouter(
      [{ path: '/allowlist-groups/:groupId', element: <AllowlistGroupPage /> }, RULES_PAGE],
      '/allowlist-groups/3',
    );
    await screen.findByRole('heading', { name: 'Who it applies to' });
    await leaveAndReturn(router, '/allowlist-groups/3', () => {
      serveGroup({ ...group, access: { ...NOBODY, is_global: true } });
    });
    await waitFor(() => {
      expect(card('Who it applies to').getByRole('checkbox', { name: 'Everyone' })).toBeChecked();
    });
  });
});
