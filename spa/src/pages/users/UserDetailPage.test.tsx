import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';
import { notPaused, pausedBy } from '@/pages/home/pauseFixtures';

import { detail, notice, serveChild } from './childFixtures';
import { UserDetailPage } from './UserDetailPage';

function render(tab = 'today') {
  return renderPage(<UserDetailPage />, {
    path: `/users/1?tab=${tab}`,
    pattern: '/users/:userId',
  });
}

function card(title: RegExp | string) {
  const heading = screen.getByRole('heading', { name: title });
  const root = heading.closest('.MuiCard-root');
  if (!(root instanceof HTMLElement)) throw new Error(`no card for ${String(title)}`);
  return within(root);
}

describe('UserDetailPage', () => {
  it("turns on refusing connections that skip OptiGate's DNS for every device of theirs", async () => {
    serveChild(detail());
    let sent: unknown = null;
    server.use(
      http.put('/api/v1/users/1/dns-pinning', async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({
          notice: { code: 'dns_pinning.enforce.on', text: 'x', params: {}, level: 'success' },
        });
      }),
    );
    render('account');
    await userEvent.click(
      await screen.findByRole('button', {
        name: "Change: Block apps that skip OptiGate's checks",
      }),
    );
    await screen.findByRole('heading', { name: "Connections that skip OptiGate's DNS" });
    const pin = card("Connections that skip OptiGate's DNS");
    expect(pin.getByText(/on every device assigned to them now or later/)).toBeInTheDocument();
    await userEvent.click(pin.getByRole('switch', { name: 'Refuse them' }));
    await waitFor(() => {
      expect(sent).toEqual({ enforce: true });
    });
  });

  it('a 404 says so and links back to the list', async () => {
    server.use(
      http.get('/api/v1/users/1', () =>
        HttpResponse.json(
          { error: { code: 'users.not_found', text: 'That child no longer exists.' } },
          { status: 404 },
        ),
      ),
    );
    render();
    expect(await screen.findByText('That child no longer exists.')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /All children/ })[0]).toHaveAttribute(
      'href',
      '/users',
    );
  });

  it('says when bedtime is off on one of their phones (internal #214)', async () => {
    serveChild(
      detail({
        now: {
          ...detail().now,
          phones_screen_time_off: [
            { device_id: 78, label: 'Test-S23', until: '2026-11-21T18:54:00Z' },
          ],
        },
      }),
    );
    render();

    expect(
      await screen.findByText(
        /Bedtime and downtime are off on Test-S23 until .*, turned off on the phone/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open device' })).toHaveAttribute(
      'href',
      '/devices/78',
    );
  });

  it('change password: required, then PUT', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/users/1/password', async ({ request }) => {
        sent.push(await request.json());
        return notice('users.password.done', 'Password updated.');
      }),
    );
    serveChild(detail());
    render('account');
    expect(await screen.findByText('kid1')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    const form = within(screen.getByRole('form', { name: 'Change password' }));
    await userEvent.click(form.getByRole('button', { name: 'Update password' }));
    expect(await form.findByText('Required')).toBeInTheDocument();
    await userEvent.type(form.getByLabelText('New password'), 's3cret');
    await userEvent.click(form.getByRole('button', { name: 'Update password' }));
    await waitFor(() => {
      expect(sent).toEqual([{ password: 's3cret' }]);
    });
    expect(await screen.findByText('Password updated.')).toBeInTheDocument();
  });

  it.each([
    { pause: notPaused(2), said: /follow only the rules for everyone\.$/ },
    { pause: notPaused(2, 1), said: /A device that is paused on its own stays paused\.$/ },
    { pause: pausedBy('device'), said: /A device that is paused on its own stays paused\.$/ },
    {
      pause: pausedBy('person'),
      said: /Alex's pause ends too, so the devices are no longer paused\.$/,
    },
    { pause: pausedBy('house'), said: /The whole house stays paused until you resume it\.$/ },
  ])('says before deleting what happens to a pause: $said', async ({ pause, said }) => {
    serveChild(detail({ now: { ...detail().now, pause } }));
    render('account');
    await userEvent.click(await screen.findByRole('button', { name: 'Delete this child' }));
    expect(within(await screen.findByRole('dialog')).getByText(said)).toBeInTheDocument();
  });

  it('deletes the child after asking, and goes back to the list', async () => {
    serveChild(detail());
    const sent: string[] = [];
    server.use(
      http.delete('/api/v1/users/:id', ({ params }) => {
        sent.push(String(params.id));
        return notice('users.delete.done', 'The child is deleted.');
      }),
    );
    const { router } = render('account');
    await userEvent.click(await screen.findByRole('button', { name: 'Delete this child' }));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByText(/^Delete Alex\? Alex's sign-in is lost/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(dialog.getByRole('button', { name: 'Delete' }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe('/users');
    });
    expect(sent).toEqual(['1']);
  });
});
