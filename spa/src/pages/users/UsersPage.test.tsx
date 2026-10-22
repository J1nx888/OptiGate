import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { UserRow, UsersResponse } from '@/api/endpoints/users';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { UsersPage } from './UsersPage';

const alex: UserRow = {
  id: 1,
  username: 'kid1',
  display_name: 'Alex',
  paused_at: null,
  domain_count: 12,
  show_count: 1,
};
const sam: UserRow = { ...alex, id: 2, username: 'kid2', display_name: 'Sam', show_count: 0 };

function serve(body: Partial<UsersResponse> = {}) {
  server.use(
    http.get('/api/v1/users', () =>
      HttpResponse.json({ items: [alex, sam], cert_banner_dismissed: true, ...body }),
    ),
  );
}

/** Records every JSON body sent to `path` and answers with a notice. */
function capture(method: 'post' | 'delete', path: string, notice = 'users.delete.done') {
  const bodies: unknown[] = [];
  server.use(
    http[method](path, async ({ request }) => {
      bodies.push(method === 'post' ? await request.json() : request.url);
      return HttpResponse.json({
        notice: { code: notice, text: 'Done.', params: {}, level: 'success' },
      });
    }),
  );
  return bodies;
}

describe('UsersPage', () => {
  it('lists users with counts, links and no banner once dismissed', async () => {
    serve();
    renderPage(<UsersPage />);
    expect(await screen.findByRole('heading', { name: 'Users (2)' })).toBeInTheDocument();
    const row = screen.getByRole('row', { name: /kid1/ });
    expect(within(row).getByRole('link', { name: '12 assigned' })).toHaveAttribute(
      'href',
      '/domains?target=user:1',
    );
    expect(within(row).getByText('1 approved')).toBeInTheDocument();
    expect(within(row).getByRole('link', { name: 'Manage' })).toHaveAttribute('href', '/users/1');
    expect(screen.queryByText('Setting up a new device or user?')).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Download users' })).toHaveAttribute(
      'href',
      '/api/v1/users/export.csv',
    );
  });

  it('shows the CA banner until dismissed', async () => {
    serve({ cert_banner_dismissed: false });
    const sent = capture(
      'post',
      '/api/v1/users/cert-banner/dismiss',
      'users.cert_banner.dismissed',
    );
    renderPage(<UsersPage />);
    expect(await screen.findByText('Setting up a new device or user?')).toBeInTheDocument();
    expect(screen.getByText(/what they type on the sign-in page/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Download CA certificate' })).toHaveAttribute(
      'href',
      '/ca-cert',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    await waitFor(() => {
      expect(sent).toEqual([{}]);
    });
  });

  it('keeps the bulk buttons disabled until a row is checked', async () => {
    serve();
    const sent = capture('post', '/api/v1/users/bulk-pause', 'users.bulk_pause.done');
    renderPage(<UsersPage />);
    const toolbar = await screen.findByRole('toolbar');
    for (const name of ['Enable', 'Disable', 'Delete']) {
      expect(within(toolbar).getByRole('button', { name })).toBeDisabled();
    }
    expect(within(toolbar).getByText(/Check users below/)).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole('row', { name: /kid2/ })).getByRole('checkbox'));
    expect(within(toolbar).getByText('1 user selected.')).toBeInTheDocument();
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Disable' }));
    await waitFor(() => {
      expect(sent).toEqual([{ ids: [2] }]);
    });
  });

  it('bulk delete confirms first and sends the checked ids', async () => {
    serve();
    const sent = capture('post', '/api/v1/users/bulk-delete', 'users.bulk_delete.done');
    renderPage(<UsersPage />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Select all' }));
    const toolbar = screen.getByRole('toolbar');
    expect(within(toolbar).getByText('2 users selected.')).toBeInTheDocument();
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete every checked user?');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(sent).toEqual([{ ids: [1, 2] }]);
    });
  });

  it('single delete names the user, and nothing is sent when cancelled', async () => {
    serve();
    const sent = capture('delete', '/api/v1/users/:id');
    renderPage(<UsersPage />);
    const row = await screen.findByRole('row', { name: /kid1/ });
    await userEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    let dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Delete kid1? This removes their login');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([]);
    await userEvent.click(within(row).getByRole('button', { name: 'Delete' }));
    dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(sent).toEqual([expect.stringMatching(/\/api\/v1\/users\/1$/)]);
    });
  });

  it('filters rows client-side', async () => {
    serve();
    renderPage(<UsersPage />);
    await userEvent.type(await screen.findByRole('searchbox', { name: 'Search users…' }), 'sam');
    expect(screen.queryByRole('row', { name: /kid1/ })).not.toBeInTheDocument();
    expect(screen.getByRole('row', { name: /kid2/ })).toBeInTheDocument();
  });

  it('add form: client-side checks, then a server field error, then success resets', async () => {
    serve({ items: [] });
    const bodies: unknown[] = [];
    let reply = 409;
    server.use(
      http.post('/api/v1/users', async ({ request }) => {
        bodies.push(await request.json());
        if (reply === 409) {
          return HttpResponse.json(
            {
              error: {
                code: 'users.add.duplicate',
                text: "Username 'kid1' already exists.",
                params: { username: 'kid1' },
                field: 'username',
              },
            },
            { status: 409 },
          );
        }
        return HttpResponse.json(
          {
            notice: {
              code: 'users.add.done',
              text: 'Added user kid3.',
              params: { username: 'kid3' },
              level: 'success',
            },
          },
          { status: 201 },
        );
      }),
    );
    renderPage(<UsersPage />);
    expect(await screen.findByText('No users yet.')).toBeInTheDocument();
    // Nothing to search or select yet.
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('toolbar')).not.toBeInTheDocument();
    const form = screen.getByRole('form', { name: 'Add user' });
    await userEvent.type(within(form).getByLabelText('Username'), 'bad name');
    await userEvent.click(within(form).getByRole('button', { name: 'Add user' }));
    expect(await within(form).findByText('Letters, numbers, _ . - only')).toBeInTheDocument();
    expect(within(form).getByText('Required')).toBeInTheDocument(); // password
    expect(bodies).toEqual([]);

    const username = within(form).getByLabelText('Username');
    await userEvent.clear(username);
    await userEvent.type(username, 'kid1');
    await userEvent.type(within(form).getByLabelText('Password'), 'pw');
    await userEvent.click(within(form).getByRole('button', { name: 'Add user' }));
    expect(await within(form).findByText('Username kid1 already exists.')).toBeInTheDocument();
    expect(bodies).toEqual([{ username: 'kid1', display_name: '', password: 'pw' }]);

    reply = 201;
    await userEvent.clear(username);
    await userEvent.type(username, 'kid3');
    await userEvent.click(within(form).getByRole('button', { name: 'Add user' }));
    expect(await screen.findByText('Added user kid3.')).toBeInTheDocument();
    await waitFor(() => {
      expect(username).toHaveValue('');
    });
  });
});
