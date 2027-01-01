import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { Home, WaitingTimeRequest } from '@/api/endpoints/home';
import type { ListedChild } from '@/api/endpoints/users';
import { listed } from '@/pages/alerts/alertFixtures';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';
import { notPaused, pausedBy } from '@/pages/home/pauseFixtures';

import { nothingWaits, notice } from './childFixtures';
import { UsersPage } from './UsersPage';

const PAUSED_AT = '2026-12-22T15:00:00Z';

const child = (over: Partial<ListedChild>): ListedChild => ({
  id: 1,
  name: 'Ava',
  pause: notPaused(3),
  schedules: [],
  phones_screen_time_off: [],
  phone_id: null,
  today: null,
  device_count: 0,
  online_count: 0,
  ...over,
});
const ava = child({
  schedules: [
    { id: 3, name: 'Free Time', lockout_all: false, until: null, shifted: false, device: null },
  ],
  device_count: 3,
  online_count: 2,
});
const ben = child({ id: 2, name: 'Ben', pause: pausedBy('person'), device_count: 1 });
const chloe = child({ id: 3, name: 'Chloe' });

const asksForTime = (id: number, userId: number): WaitingTimeRequest => ({
  id,
  device_id: 7,
  user_id: userId,
  person: 'Ava',
  label: null,
  created_at: PAUSED_AT,
});

/** A box with these children, which pauses and adds as it is asked. Returns
 *  what was sent to change something. */
function serve(initial: ListedChild[], home: Partial<Home> = {}) {
  let people = initial;
  const sent: [string, unknown][] = [];
  const pauses = (action: 'pause' | 'resume') =>
    http.post(`/api/v1/users/bulk-${action}`, async ({ request }) => {
      sent.push([action, await request.json()]);
      people = people.map((c) => ({
        ...c,
        pause: action === 'pause' ? pausedBy('person') : notPaused(),
      }));
      return notice(`users.bulk_${action}.done`, 'Done.');
    });
  server.use(
    http.get('/api/v1/users', () => HttpResponse.json({ items: people })),
    http.get('/api/v1/home', () => HttpResponse.json({ ...nothingWaits, ...home })),
    http.get('/api/v1/safety-alerts', () =>
      HttpResponse.json({ alerts: [listed({ user_id: ava.id })] }),
    ),
    pauses('pause'),
    pauses('resume'),
    http.post('/api/v1/users', async ({ request }) => {
      sent.push(['add', await request.json()]);
      people = [ava];
      return HttpResponse.json(
        { notice: { code: 'users.add.done', text: '', params: { name: 'Ava' }, level: 'success' } },
        { status: 201 },
      );
    }),
  );
  return sent;
}

const row = async (name: string) => {
  const list = await screen.findByRole('list', { name: 'Children' });
  const found = within(list)
    .getAllByRole('listitem')
    .find((item) => within(item).queryByText(name));
  if (!found) throw new Error(`no row for ${name}`);
  return within(found);
};
const button = (name: string) => screen.findByRole('button', { name });

describe('UsersPage', () => {
  it('has a row for each child, with what is on, what waits and their devices', async () => {
    serve([ava, ben, chloe], { time_requests: [asksForTime(1, ava.id), asksForTime(2, ben.id)] });
    renderPage(<UsersPage />);

    const avas = await row('Ava');
    expect(avas.getByText('Free Time is on')).toBeInTheDocument();
    expect(avas.getByText('3 devices, 2 online')).toBeInTheDocument();
    expect(await avas.findByText('2 waiting')).toBeInTheDocument();
    expect(avas.queryByText('Paused')).not.toBeInTheDocument();
    expect(avas.getByRole('link', { name: 'Open Ava' })).toHaveAttribute('href', '/users/1');

    const bens = await row('Ben');
    expect(bens.getByText('Paused')).toBeInTheDocument();
    expect(bens.getByText(/^Internet paused since/)).toBeInTheDocument();
    expect(bens.getByText('1 waiting')).toBeInTheDocument();
    // None online now says nothing: a quiet device may only be asleep.
    expect(bens.getByText('1 device')).toBeInTheDocument();
    expect(bens.getByRole('button', { name: 'Resume Ben' })).toBeInTheDocument();

    const chloes = await row('Chloe');
    expect(chloes.getByText('No schedule on right now')).toBeInTheDocument();
    expect(chloes.getByText('No devices yet')).toBeInTheDocument();
    expect(chloes.queryByText(/waiting/)).not.toBeInTheDocument();
  });

  it('pauses everyone after asking, and resumes everyone at once', async () => {
    const sent = serve([ava, ben]);
    renderPage(<UsersPage />);
    const all = { ids: [1, 2] };

    await userEvent.click(await button('Pause everyone'));
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByText(/on all of the children's devices/)).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(dialog.getByRole('button', { name: 'Pause' }));

    await userEvent.click(await button('Resume everyone'));
    expect(await button('Pause everyone')).toBeInTheDocument();
    expect(sent).toEqual([
      ['pause', all],
      ['resume', all],
    ]);
  });

  it('leaves resuming to the whole house while that is what is paused', async () => {
    serve([child({ pause: pausedBy('house') }), child({ id: 2, name: 'Ben' })]);
    renderPage(<UsersPage />);

    expect((await row('Ava')).getByText(/^The whole house is paused since/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Pause|Resume) everyone$/ })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Resume Ava' })).toBeNull();
  });

  it('an empty list says so and has the form open, which closes once a child is added', async () => {
    const sent = serve([]);
    renderPage(<UsersPage />);
    expect(await screen.findByText(/^No children yet/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pause everyone' })).not.toBeInTheDocument();

    const form = within(screen.getByRole('form', { name: 'Add a child' }));
    await userEvent.type(form.getByLabelText('Name'), 'Ava');
    await userEvent.type(form.getByLabelText('Sign-in name'), 'ava');
    await userEvent.type(form.getByLabelText('Password'), 'pw');
    await userEvent.click(form.getByRole('button', { name: 'Add' }));

    expect(await screen.findByText('Added Ava.')).toBeInTheDocument();
    expect((await row('Ava')).getByText('3 devices, 2 online')).toBeInTheDocument();
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    expect(sent).toEqual([['add', { display_name: 'Ava', username: 'ava', password: 'pw' }]]);
  });

  it('says on each field what is missing or refused', async () => {
    const sent = serve([ava]);
    server.use(
      http.post('/api/v1/users', () =>
        HttpResponse.json(
          {
            error: {
              code: 'users.add.duplicate',
              text: '',
              params: { username: 'ben' },
              field: 'username',
            },
          },
          { status: 409 },
        ),
      ),
    );
    renderPage(<UsersPage />);
    const open = await button('Add a child');
    expect(open).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(open);
    expect(open).toHaveAttribute('aria-expanded', 'true');

    const form = within(screen.getByRole('form', { name: 'Add a child' }));
    const add = form.getByRole('button', { name: 'Add' });
    const username = form.getByLabelText('Sign-in name');
    await userEvent.type(username, 'ben b');
    await userEvent.type(form.getByLabelText('Name'), ' ');
    await userEvent.click(add);
    expect(await form.findByText('Type a name first')).toBeInTheDocument();
    expect(form.getByText('Only letters, numbers and _ . -')).toBeInTheDocument();
    expect(form.getByText('Type a password first')).toBeInTheDocument();

    await userEvent.type(form.getByLabelText('Name'), 'Ben');
    await userEvent.clear(username);
    await userEvent.type(form.getByLabelText('Password'), 'pw');
    await userEvent.click(add);
    expect(await form.findByText('Type a sign-in name first')).toBeInTheDocument();

    await userEvent.type(username, 'ben');
    await userEvent.click(add);
    expect(
      await form.findByText('The sign-in name ben is already taken. Choose another one.'),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('form')).not.toBeInTheDocument();
    });
  });

  it('has the certificate and the list as a file folded away', async () => {
    serve([ava]);
    renderPage(<UsersPage />);
    const more = await button('More');
    expect(more).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(more);

    expect(screen.getByRole('link', { name: 'Download the certificate' })).toHaveAttribute(
      'href',
      '/ca-cert',
    );
    expect(screen.getByRole('link', { name: 'Download' })).toHaveAttribute(
      'href',
      '/api/v1/users/export.csv',
    );
  });
});
