import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CrunchyrollPerson, CrunchyrollView } from '@/api/endpoints/integrations';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import type { IntegrationTab } from '../layout/tabs';
import { CrunchyrollPage } from './CrunchyrollPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

const TABLET = { id: 11, label: 'Tablet', bump_eligible: true };
const CONSOLE = { id: 12, label: 'Console', bump_eligible: false };

function person(over: Partial<CrunchyrollPerson> = {}): CrunchyrollPerson {
  return {
    id: 1,
    display_name: 'Ava',
    enabled: true,
    shows: 0,
    devices: [],
    ...over,
  };
}

function view(over: Partial<CrunchyrollView> = {}): CrunchyrollView {
  return {
    series: [
      {
        series_id: 'G R/1',
        series_name: 'One Piece',
        users: [
          { id: 1, name: 'Ava' },
          { id: 2, name: 'Ben' },
        ],
      },
    ],
    unwatched: [],
    known_series: [{ series_id: 'G R/1', series_name: 'One Piece' }],
    enabled: true,
    has_stash: false,
    rule_in_the_way: null,
    devices_decrypted: 1,
    devices_blocked: ['Console'],
    users: [
      person({ id: 1, display_name: 'Ava', shows: 1, devices: [TABLET] }),
      person({ id: 2, display_name: 'Ben', enabled: false, devices: [CONSOLE] }),
    ],
    required_domains: [
      {
        id: 7,
        pattern: 'crunchyroll\\.com',
        pattern_display: 'crunchyroll.com',
        is_regex: false,
        mode: 'splice',
        note: 'Main site',
      },
    ],
    ...over,
  };
}

function serve(body: CrunchyrollView) {
  server.use(http.get('/api/v1/integrations/crunchyroll', () => HttpResponse.json(body)));
}

const show = (tab: IntegrationTab) =>
  renderPage(<CrunchyrollPage />, {
    path: `/integrations/crunchyroll?tab=${tab}`,
    pattern: '*',
  });

const click = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }));

/** Opens "Add a show". */
async function openForm() {
  await click('Add a show');
  return within(await screen.findByRole('form', { name: 'Add a show' }));
}

describe('CrunchyrollPage', () => {
  it('lists shows nobody is watching, and keeps or removes one', async () => {
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/integrations/crunchyroll/unwatched/keep', async ({ request }) => {
        calls.push(`keep ${JSON.stringify(await request.json())}`);
        return notice('integrations.unwatched.kept', 'Kept.');
      }),
      http.delete('/api/v1/integrations/crunchyroll/shows/:seriesId', ({ params }) => {
        calls.push(`remove ${String(params.seriesId)}`);
        return notice('integrations.crunchyroll.removed_all', 'Removed.');
      }),
    );
    serve(
      view({
        unwatched: [
          {
            kind: 'show',
            target_id: 'G R/1',
            title: 'One Piece',
            days: 3,
            reminder: false,
            removed_by: ['Ava', 'Ben'],
          },
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);

    const unwatched = await screen.findByRole('list', { name: 'Approvals nobody is watching' });
    const row = within(unwatched).getByRole('listitem');
    expect(row).toHaveTextContent('Removed by Ava, Ben');
    expect(row).toHaveTextContent('Nobody has had it for 3 days');
    expect(within(row).getByRole('link', { name: 'One Piece' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/G%20R%2F1',
    );

    await userEvent.click(within(row).getByRole('button', { name: 'Keep One Piece' }));
    await userEvent.click(
      within(row).getByRole('button', { name: 'Remove the approval for One Piece' }),
    );
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove approval' }));

    await waitFor(() => {
      expect(calls).toEqual(['keep {"target_id":"G R/1"}', 'remove G R/1']);
    });
  });

  it("links to a rule of the parent's that is used instead of the show check", async () => {
    const pattern = 'www\\.crunchyroll\\.com';
    const rule = { id: 31, pattern, pattern_display: 'www.crunchyroll.com', is_regex: false };
    serve(view({ rule_in_the_way: rule }));
    show('children');
    const warning = await screen.findByRole('alert');
    expect(warning).toHaveTextContent(/is used instead of the show check/);
    expect(within(warning).getByRole('link', { name: 'www.crunchyroll.com' })).toHaveAttribute(
      'href',
      '/domains/31',
    );
  });

  it('says who a show is for, and takes it from one child (series id encoded)', async () => {
    const urls: string[] = [];
    server.use(
      http.delete(
        '/api/v1/integrations/crunchyroll/shows/:seriesId/users/:userId',
        ({ request }) => {
          urls.push(new URL(request.url).pathname);
          return notice('integrations.crunchyroll.removed_from_user', 'Removed.');
        },
      ),
    );
    serve(view());
    renderPage(<CrunchyrollPage />);
    expect(await screen.findByRole('tab', { name: 'Shows', selected: true })).toBeInTheDocument();
    expect(screen.getByText('For Ava and Ben.')).toBeInTheDocument();
    // The show opens on Crunchyroll (internal #228).
    expect(await screen.findByRole('link', { name: 'One Piece' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/G%20R%2F1',
    );
    await click('Change: One Piece');
    await click('Remove One Piece for Ben only');
    await waitFor(() => {
      expect(urls).toEqual(['/api/v1/integrations/crunchyroll/shows/G%20R%2F1/users/2']);
    });
  });

  it('"Remove from everyone" asks first, with the show and how many children', async () => {
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/integrations/crunchyroll/shows/:seriesId', ({ params }) => {
        removed.push(String(params.seriesId));
        return notice('integrations.crunchyroll.removed_all', 'Removed the show from 2 user(s).');
      }),
    );
    serve(view());
    show('approved');
    await click('Change: One Piece');
    await click('Remove One Piece from everyone');
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Remove One Piece? 2 children can no longer watch it.');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove from everyone' }));
    await waitFor(() => {
      expect(removed).toEqual(['G R/1']);
    });
  });

  it('approve: a picked show wins; otherwise URL + name; with the checked users', async () => {
    const sent: unknown[] = [];
    server.use(
      http.post('/api/v1/integrations/crunchyroll/approvals', async ({ request }) => {
        sent.push(await request.json());
        return notice('integrations.crunchyroll.approved', 'Approved.');
      }),
    );
    serve(view());
    show('approved');
    let form = await openForm();
    await userEvent.type(
      form.getByLabelText('Paste a Crunchyroll link'),
      'https://www.crunchyroll.com/series/GX/x',
    );
    await userEvent.type(form.getByLabelText('Name (filled in from the link)'), 'X');
    await userEvent.click(form.getByRole('checkbox', { name: 'Ben' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { user_ids: [2], url: 'https://www.crunchyroll.com/series/GX/x', name: 'X' },
      ]);
    });

    // It closed. Now a known show, for two children.
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a show' })).not.toBeInTheDocument();
    });
    form = await openForm();
    await userEvent.click(form.getByRole('combobox', { name: /Pick a show you approved before/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'One Piece' }));
    await userEvent.type(form.getByLabelText('Paste a Crunchyroll link'), 'https://x');
    await userEvent.click(form.getByRole('checkbox', { name: 'Ava' }));
    await userEvent.click(form.getByRole('checkbox', { name: 'Ben' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(sent[1]).toEqual({ user_ids: [1, 2], existing_series_id: 'G R/1' });
    });
  });

  it('a "no users" error lands on the user checkboxes', async () => {
    server.use(
      http.post('/api/v1/integrations/crunchyroll/approvals', () =>
        HttpResponse.json(
          {
            error: {
              code: 'integrations.crunchyroll.no_users',
              text: 'Pick at least one user to approve the show for.',
              field: 'user_ids',
            },
          },
          { status: 400 },
        ),
      ),
    );
    serve(view({ known_series: [] }));
    show('approved');
    const form = await openForm();
    // No shows on record: no picker.
    expect(form.queryByRole('combobox')).not.toBeInTheDocument();
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    expect(
      await form.findByText('Pick at least one user to approve the show for.'),
    ).toBeInTheDocument();
  });

  it('says so when nothing is approved, and when there are no children to add one for', async () => {
    serve(view({ series: [], known_series: [], users: [] }));
    show('approved');
    expect(await screen.findByText('Nothing approved yet.')).toBeInTheDocument();
    await click('Add a show');
    expect(screen.queryByRole('form', { name: 'Add a show' })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Children' })).toHaveAttribute('href', '/users');
  });

  it('lists the sites it needs, each with its own page', async () => {
    serve(view());
    show('setup');
    expect(await screen.findByText('1 allowed')).toBeInTheDocument();
    await click('See them');
    const site = within(screen.getByRole('list', { name: 'Sites it needs' })).getByRole('listitem');
    expect(site).toHaveTextContent('crunchyroll.com');
    expect(site).toHaveTextContent('Main site');
    // Read-only here: nothing besides the link to its page.
    expect(within(site).queryByRole('button')).not.toBeInTheDocument();
    expect(within(site).getByRole('link', { name: 'Manage' })).toHaveAttribute(
      'href',
      '/domains/7',
    );
  });

  it('says where a request for a show is answered', async () => {
    serve(view());
    show('waiting');
    expect(await screen.findByText(/^When a child asks for a show/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/');
  });
});

describe('CrunchyrollPage: the on/off switches (internal #172)', () => {
  function capture(path: string, code: string) {
    const sent: { url: string; body: unknown }[] = [];
    server.use(
      http.put(path, async ({ request }) => {
        sent.push({ url: new URL(request.url).pathname, body: await request.json() });
        return notice(code, 'done');
      }),
    );
    return sent;
  }

  it('opens on Setup while it is off, and says what is kept', async () => {
    serve(view({ enabled: false }));
    renderPage(<CrunchyrollPage />);
    expect(await screen.findByText('Off. When on, only shows you approve play.')).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Setup', selected: true })).toBeInTheDocument();
    expect(screen.getByText(/watching needs a show you approved/)).toBeInTheDocument();
    expect(screen.getByText(/1 approval from before is kept/)).toBeInTheDocument();
    expect(screen.queryByText('Sites it needs')).not.toBeInTheDocument();
  });

  it('turns on only after the admin agrees to what will change, with this household’s numbers', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/enabled', 'integrations.switch.on');
    serve(
      view({
        enabled: false,
        has_stash: true,
        devices_decrypted: 2,
        devices_blocked: ['Console', 'Shared TV'],
        users: [
          person({ id: 1, display_name: 'Ava', shows: 2 }),
          person({ id: 2, display_name: 'Ben', shows: 0 }),
          person({ id: 3, display_name: 'Chloe', enabled: false }),
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);
    await click('Turn on Crunchyroll approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn on Crunchyroll integration?' });
    const text = within(dialog);
    expect(
      text.getByText(/decrypted on the 2 devices with "Single pages and shows" on/),
    ).toBeInTheDocument();
    expect(text.getByText(/2 people are switched on/)).toBeInTheDocument();
    expect(text.getByText(/1 of them can't watch anything: Ben\./)).toBeInTheDocument();
    expect(
      text.getByText(
        /blocked on the 2 devices without "Single pages and shows": Console, Shared TV\./,
      ),
    ).toBeInTheDocument();
    expect(text.getByText(/Nobody is signed out of Crunchyroll/)).toBeInTheDocument();
    expect(text.getByText(/settings from the last time it was on come back/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/enabled', body: { enabled: true } },
      ]);
    });
  });

  it('cancelling changes nothing', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/enabled', 'integrations.switch.on');
    serve(view({ enabled: false }));
    renderPage(<CrunchyrollPage />);
    await click('Turn on Crunchyroll approvals');
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }),
    );
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([]);
  });

  it('turning off warns that nobody is signed out, and that approvals are kept', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/enabled', 'integrations.switch.off');
    serve(view());
    show('setup');
    await click('Turn off Crunchyroll approvals');
    const text = within(
      await screen.findByRole('dialog', { name: 'Turn off Crunchyroll integration?' }),
    );
    expect(
      text.getByText(/switched on for 1 people and decrypted on 1 devices/),
    ).toBeInTheDocument();
    expect(text.getByText(/including shows you have not approved/)).toBeInTheDocument();
    expect(
      text.getByText(/The 1 device without "Single pages and shows" is no longer blocked/),
    ).toBeInTheDocument();
    expect(text.getByText(/Your 1 approved show and all settings are kept/)).toBeInTheDocument();
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/enabled', body: { enabled: false } },
      ]);
    });
  });

  it('says how it is for each child, with the devices it does not work on', async () => {
    serve(
      view({
        users: [
          person({ id: 1, display_name: 'Ava', shows: 3, devices: [TABLET, CONSOLE] }),
          person({ id: 2, display_name: 'Ben', devices: [TABLET] }),
          person({ id: 3, display_name: 'Chloe', enabled: false }),
        ],
      }),
    );
    show('children');
    expect(
      await screen.findByText('On. 3 shows. 1 of 2 devices is not ready.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "On. Nothing approved, so they can't watch anything. Their device is ready.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('Off. Crunchyroll follows the usual rules.')).toBeInTheDocument();

    await click(/^See why/);
    const why = within(await screen.findByRole('dialog'));
    expect(why.getByText(/Crunchyroll is blocked on these until then/)).toBeInTheDocument();
    expect(why.getByRole('link', { name: 'Console' })).toHaveAttribute('href', '/devices/12');
  });

  it('opens a child’s own shows from their row', async () => {
    serve(view());
    show('children');
    await click('Change: Ava');
    expect(screen.getByRole('link', { name: 'Shows of Ava' })).toHaveAttribute(
      'href',
      '/users/1?tab=sites',
    );
  });

  it('switching a person off says they are no longer restricted, then saves', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/people/:id', 'integrations.person.off');
    serve(view());
    show('children');
    await click('Change: Ava');
    await click('Turn off for Ava');
    const text = within(
      await screen.findByRole('dialog', { name: 'Switch Crunchyroll integration off for Ava?' }),
    );
    expect(text.getByText(/Ava is no longer restricted by it/)).toBeInTheDocument();
    expect(
      text.getByText(/Their 1 device with "Single pages and shows" on still decrypts Crunchyroll/),
    ).toBeInTheDocument();
    expect(text.getByText(/Their 1 approved show is kept/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/people/1', body: { enabled: false } },
      ]);
    });
  });

  it('switching a person on names their devices that stay blocked', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/people/:id', 'integrations.person.on');
    serve(view());
    show('children');
    await click('Turn on for Ben');
    const text = within(
      await screen.findByRole('dialog', { name: 'Switch Crunchyroll integration on for Ben?' }),
    );
    expect(text.getByText(/nothing is approved for them yet/)).toBeInTheDocument();
    expect(
      text.getByText(/stays blocked on their 1 device without "Single pages and shows": Console\./),
    ).toBeInTheDocument();
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/people/2', body: { enabled: true } },
      ]);
    });
  });
});
