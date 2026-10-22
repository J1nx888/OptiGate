import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CrunchyrollPerson, CrunchyrollView } from '@/api/endpoints/integrations';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { CrunchyrollPage } from './CrunchyrollPage';

const notice = (code: string, text: string) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } });

function person(over: Partial<CrunchyrollPerson> = {}): CrunchyrollPerson {
  return {
    id: 1,
    display_name: 'Alex',
    enabled: true,
    shows: 0,
    devices_decrypted: [],
    devices_blocked: [],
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
          { id: 1, name: 'Alex' },
          { id: 2, name: 'Sam' },
        ],
      },
    ],
    unwatched: [],
    known_series: [{ series_id: 'G R/1', series_name: 'One Piece' }],
    enabled: true,
    has_stash: false,
    devices_decrypted: 1,
    devices_blocked: ['Console'],
    users: [
      person({ id: 1, display_name: 'Alex', shows: 1, devices_decrypted: ['Tablet'] }),
      person({ id: 2, display_name: 'Sam', enabled: false, devices_blocked: ['Console'] }),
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

function card(title: RegExp | string) {
  const root = screen.getByRole('heading', { name: title }).closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error('no card');
  return within(root);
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
            removed_by: ['Alex', 'Sam'],
          },
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);

    const unwatched = await screen.findByRole('table', { name: 'Approvals nobody is watching' });
    const row = within(unwatched).getByRole('row', { name: /One Piece/ });
    expect(row).toHaveTextContent('Removed by Alex, Sam');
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

  it('a user chip removes the show for that user only (series id encoded)', async () => {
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
    await screen.findByRole('heading', { name: 'Approved Crunchyroll shows — everyone (1)' });
    const row = screen.getByRole('row', { name: /One Piece/ });
    expect(row).toHaveTextContent('G R/1');
    // The show opens on Crunchyroll (internal #228).
    expect(await within(row).findByRole('link', { name: 'One Piece' })).toHaveAttribute(
      'href',
      'https://www.crunchyroll.com/series/G%20R%2F1',
    );
    await userEvent.click(within(row).getByRole('button', { name: 'Remove for Sam only' }));
    await waitFor(() => {
      expect(urls).toEqual(['/api/v1/integrations/crunchyroll/shows/G%20R%2F1/users/2']);
    });
  });

  it('"Remove from everyone" confirms with the show and user count', async () => {
    const removed: string[] = [];
    server.use(
      http.delete('/api/v1/integrations/crunchyroll/shows/:seriesId', ({ params }) => {
        removed.push(String(params.seriesId));
        return notice('integrations.crunchyroll.removed_all', 'Removed the show from 2 user(s).');
      }),
    );
    serve(view());
    renderPage(<CrunchyrollPage />);
    const row = await screen.findByRole('row', { name: /One Piece/ });
    await userEvent.click(within(row).getByRole('button', { name: 'Remove from everyone' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Remove One Piece from all 2 users?');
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
    renderPage(<CrunchyrollPage />);
    await screen.findByRole('heading', { name: 'Approve a show for one or more users' });
    const form = card('Approve a show for one or more users');
    await userEvent.type(
      form.getByLabelText('Paste a new Crunchyroll series URL'),
      'https://www.crunchyroll.com/series/GX/x',
    );
    await userEvent.type(form.getByLabelText('Name (auto-filled, editable)'), 'X');
    await userEvent.click(form.getByRole('checkbox', { name: 'Sam' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve show' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { user_ids: [2], url: 'https://www.crunchyroll.com/series/GX/x', name: 'X' },
      ]);
    });

    // The form reset; now pick a known show and two users.
    await waitFor(() => {
      expect(form.getByRole('checkbox', { name: 'Sam' })).not.toBeChecked();
    });
    await userEvent.click(form.getByRole('combobox', { name: /Pick a show already on record/ }));
    await userEvent.click(await screen.findByRole('option', { name: 'One Piece' }));
    await userEvent.type(form.getByLabelText('Paste a new Crunchyroll series URL'), 'https://x');
    await userEvent.click(form.getByRole('checkbox', { name: 'Alex' }));
    await userEvent.click(form.getByRole('checkbox', { name: 'Sam' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve show' }));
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
    renderPage(<CrunchyrollPage />);
    await screen.findByRole('heading', { name: 'Approve a show for one or more users' });
    const form = card('Approve a show for one or more users');
    // No shows on record: no picker.
    expect(form.queryByRole('combobox')).not.toBeInTheDocument();
    await userEvent.click(form.getByRole('button', { name: 'Approve show' }));
    expect(
      await form.findByText('Pick at least one user to approve the show for.'),
    ).toBeInTheDocument();
  });

  it('no users yet: a hint linking to Users instead of the form; empty shows table', async () => {
    serve(view({ series: [], known_series: [], users: [] }));
    renderPage(<CrunchyrollPage />);
    expect(
      await screen.findByText('No Crunchyroll shows approved for anyone yet.'),
    ).toBeInTheDocument();
    const approve = card('Approve a show for one or more users');
    expect(approve.queryByRole('form')).not.toBeInTheDocument();
    expect(approve.getByRole('link', { name: 'Users' })).toHaveAttribute('href', '/users');
  });

  it('required domains link to their domain page (classic until step 14)', async () => {
    serve(view());
    renderPage(<CrunchyrollPage />);
    await screen.findByRole('heading', { name: 'Required domains (1)' });
    const required = card('Required domains (1)');
    const row = required.getByRole('row', { name: /crunchyroll\.com/ });
    expect(row).toHaveTextContent('Main site');
    // Read-only here: no delete or other action besides Manage.
    expect(within(row).queryByRole('button')).not.toBeInTheDocument();
    expect(within(row).getByRole('link', { name: 'Manage' })).toHaveAttribute('href', '/domains/7');
    // The hint's <code> and the table cell.
    expect(required.getAllByText('crunchyroll.com', { selector: 'code' })).toHaveLength(2);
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

  it('is only a setup card while the integration is off', async () => {
    serve(view({ enabled: false }));
    renderPage(<CrunchyrollPage />);
    expect(await screen.findByText(/Crunchyroll integration is off/)).toBeInTheDocument();
    expect(screen.getByText(/1 approved show from before is kept/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'People' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Required domains/ })).not.toBeInTheDocument();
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
          person({ id: 1, display_name: 'Alex', shows: 2 }),
          person({ id: 2, display_name: 'Sam', shows: 0 }),
          person({ id: 3, display_name: 'Jordan', enabled: false }),
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Turn on Crunchyroll integration' }),
    );
    const dialog = await screen.findByRole('dialog', { name: 'Turn on Crunchyroll integration?' });
    const text = within(dialog);
    expect(text.getByText(/decrypted on the 2 devices with SSL-Bump/)).toBeInTheDocument();
    expect(text.getByText(/2 people are switched on/)).toBeInTheDocument();
    expect(text.getByText(/1 of them can't watch anything: Sam\./)).toBeInTheDocument();
    expect(
      text.getByText(/blocked on the 2 devices without SSL-Bump: Console, Shared TV\./),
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
    await userEvent.click(
      await screen.findByRole('button', { name: 'Turn on Crunchyroll integration' }),
    );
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
    renderPage(<CrunchyrollPage />);
    expect(await screen.findByText('On')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    const text = within(
      await screen.findByRole('dialog', { name: 'Turn off Crunchyroll integration?' }),
    );
    expect(
      text.getByText(/switched on for 1 people and decrypted on 1 devices/),
    ).toBeInTheDocument();
    expect(text.getByText(/including shows you have not approved/)).toBeInTheDocument();
    expect(
      text.getByText(/The 1 device without SSL-Bump is no longer blocked/),
    ).toBeInTheDocument();
    expect(text.getByText(/Your 1 approved show and all settings are kept/)).toBeInTheDocument();
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/enabled', body: { enabled: false } },
      ]);
    });
  });

  it('lists who is switched on and what applies to each', async () => {
    serve(
      view({
        users: [
          person({ id: 1, display_name: 'Alex', shows: 3 }),
          person({ id: 2, display_name: 'Sam', shows: 0 }),
          person({ id: 3, display_name: 'Jordan', enabled: false }),
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);
    expect(await screen.findByLabelText('Crunchyroll integration for Alex')).toBeChecked();
    const people = card('People');
    const row = (name: string) => within(people.getByRole('row', { name: new RegExp(name) }));
    expect(row('Alex').getByText('3 approved shows')).toBeInTheDocument();
    expect(row('Sam').getByText(/Nothing approved: can't watch anything/)).toBeInTheDocument();
    expect(people.getByLabelText('Crunchyroll integration for Jordan')).not.toBeChecked();
    expect(row('Jordan').getByText('Not restricted by it')).toBeInTheDocument();
  });

  it("says how many of each person's devices it works on, as the popups count them (internal #227)", async () => {
    serve(
      view({
        users: [
          person({
            id: 1,
            display_name: 'Alex',
            shows: 1,
            devices_decrypted: ['Tablet'],
            devices_blocked: ['Console'],
          }),
          person({ id: 2, display_name: 'Sam', shows: 1 }),
          person({ id: 3, display_name: 'Jordan', enabled: false, devices_decrypted: ['Phone'] }),
        ],
      }),
    );
    renderPage(<CrunchyrollPage />);
    await screen.findByLabelText('Crunchyroll integration for Alex');
    const people = card('People');
    const row = (name: string) => within(people.getByRole('row', { name: new RegExp(name) }));
    expect(row('Alex').getByText('1 of 2 devices ready')).toBeInTheDocument();
    expect(row('Alex').getByText("1 won't work")).toBeInTheDocument();
    expect(
      row('Alex').getByText(/Crunchyroll is blocked instead of checked: Console/),
    ).toBeInTheDocument();
    expect(row('Sam').getByText(/No devices yet/)).toBeInTheDocument();
    expect(row('Jordan').getByText('Not affected')).toBeInTheDocument();

    await userEvent.click(people.getByLabelText('Crunchyroll integration for Alex'));
    const text = within(
      await screen.findByRole('dialog', { name: 'Switch Crunchyroll integration off for Alex?' }),
    );
    expect(
      text.getByText(/Their 1 device with SSL-Bump still decrypts Crunchyroll/),
    ).toBeInTheDocument();
  });

  it('switching a person off says they are no longer restricted, then saves', async () => {
    const sent = capture('/api/v1/integrations/crunchyroll/people/:id', 'integrations.person.off');
    serve(view());
    renderPage(<CrunchyrollPage />);
    await userEvent.click(await screen.findByLabelText('Crunchyroll integration for Alex'));
    const text = within(
      await screen.findByRole('dialog', { name: 'Switch Crunchyroll integration off for Alex?' }),
    );
    expect(text.getByText(/Alex is no longer restricted by it/)).toBeInTheDocument();
    expect(
      text.getByText(/Their 1 device with SSL-Bump still decrypts Crunchyroll/),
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
    renderPage(<CrunchyrollPage />);
    await userEvent.click(await screen.findByLabelText('Crunchyroll integration for Sam'));
    const text = within(
      await screen.findByRole('dialog', { name: 'Switch Crunchyroll integration on for Sam?' }),
    );
    expect(text.getByText(/nothing is approved for them yet/)).toBeInTheDocument();
    expect(
      text.getByText(/stays blocked on their 1 device without SSL-Bump: Console\./),
    ).toBeInTheDocument();
    await userEvent.click(text.getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([
        { url: '/api/v1/integrations/crunchyroll/people/2', body: { enabled: true } },
      ]);
    });
  });
});
