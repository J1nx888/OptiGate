import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import type { IntegrationTab } from '@/pages/integrations/layout/tabs';
import { renderPage } from '@/test/renderWithProviders';

import type { DiscordPerson, DiscordRequest, DiscordServer, DiscordView } from './api';
import { DiscordPage } from './DiscordPage';

const BASE = '/api/v1/integrations/discord';
const SERVER_ID = '1000000000000000001';

const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'OK', params: {}, level: 'success' } });

const AVA: DiscordPerson = {
  id: 1,
  display_name: 'Ava',
  enabled: true,
  approved_servers: 1,
  devices: [{ id: 5, label: 'Laptop', bump_eligible: true }],
  account: null,
  servers_in: [],
};

const BEN: DiscordPerson = {
  id: 2,
  display_name: 'Ben',
  enabled: true,
  approved_servers: 0,
  devices: [{ id: 6, label: 'Tablet', bump_eligible: false }],
  account: null,
  servers_in: [],
};

const CHLOE: DiscordPerson = { ...AVA, id: 3, display_name: 'Chloe', enabled: false, devices: [] };

const NAMED: DiscordServer = {
  server_id: '1000000000000000002',
  name: 'Gaming Hub',
  icon: null,
  age_restricted: false,
  people: [{ id: 1, display_name: 'Ava' }],
};

const UNNAMED: DiscordServer = {
  server_id: SERVER_ID,
  name: null,
  icon: null,
  age_restricted: true,
  people: [{ id: 2, display_name: 'Ben' }],
};

const REQUEST: DiscordRequest = {
  id: 7,
  server_id: SERVER_ID,
  name: 'Pixel Club',
  age_restricted: true,
  asked_at: '2026-11-27T16:12:00Z',
  requester: { user_id: 1, device_id: null, name: 'Ava' },
};

function view(over: Partial<DiscordView> = {}): DiscordView {
  return {
    enabled: true,
    credentials_set: false,
    bot_token_set: false,
    redirect_uri: 'https://optigate.home/kids/api/v1/discord/connected',
    people: [AVA, BEN, CHLOE],
    servers: [NAMED, UNNAMED],
    requests: [],
    ...over,
  };
}

function serve(tab: IntegrationTab, over: Partial<DiscordView> = {}) {
  server.use(http.get(BASE, () => HttpResponse.json(view(over))));
  renderPage(<DiscordPage />, { path: `/integrations/discord?tab=${tab}`, pattern: '*' });
}

const click = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }));

/** Records each body sent to `method path` and answers with a notice. */
function record(method: 'put' | 'post' | 'delete', path: string, code: string) {
  const sent: unknown[] = [];
  server.use(
    http[method](`${BASE}${path}`, async ({ request: req, params }) => {
      sent.push(method === 'delete' ? params : await req.json());
      return ok(code);
    }),
  );
  return sent;
}

const ACCOUNT = {
  name: 'pixelfan',
  connected_at: '2026-11-27T14:00:00Z',
  checked_at: '2026-11-27T14:12:00Z',
  reconnect_needed: false,
};

const JOINED = {
  icon: null,
  age_restricted: false,
  first_seen_at: '2026-11-27T14:00:00Z',
  gone_since: null,
};

/** Ava with an account that is in two servers and left a third. */
const CONNECTED: DiscordPerson = {
  ...AVA,
  account: ACCOUNT,
  servers_in: [
    { ...JOINED, server_id: '1000000000000000002', name: 'Gaming Hub', approved: true },
    { ...JOINED, server_id: SERVER_ID, name: 'Robotics Club', approved: false },
    {
      ...JOINED,
      server_id: '1000000000000000003',
      name: 'Art Corner',
      approved: true,
      gone_since: '2026-11-25T14:00:00Z',
    },
  ],
};

describe('the switch', () => {
  it('says what it does while off and turns on after the admin agrees', async () => {
    const sent = record('put', '/enabled', 'discord.enable.on');
    serve('setup', { enabled: false });
    expect(
      await screen.findByText('Off. When on, only servers you approve can be joined.'),
    ).toBeVisible();
    expect(screen.getByText(/can join or preview only the servers/)).toBeVisible();
    await click('Turn on Discord approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn on Discord integration?' });
    expect(
      within(dialog).getByText('2 people switched on before are checked again at once.'),
    ).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('turns off after the admin agrees', async () => {
    const sent = record('put', '/enabled', 'discord.enable.off');
    serve('setup');
    await click('Turn off Discord approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn off Discord integration?' });
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false }]);
    });
  });
});

describe('the servers', () => {
  it('approves a pasted invite for the children ticked', async () => {
    const sent = record('post', '/servers/invite', 'discord.server.approved');
    serve('approved');
    await click('Add a server');
    const form = within(await screen.findByRole('form', { name: 'Add a server' }));
    const approve = form.getByRole('button', { name: 'Approve' });
    expect(approve).toBeDisabled();
    await userEvent.type(form.getByLabelText('Invite link'), 'https://discord.gg/abcdefgh');
    await userEvent.click(form.getByRole('checkbox', { name: 'Ben' }));
    await userEvent.click(approve);
    await waitFor(() => {
      expect(sent).toEqual([{ invite: 'https://discord.gg/abcdefgh', user_ids: [2] }]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a server' })).not.toBeInTheDocument();
    });
  });

  it('shows one known only by its id, its age mark, and who each is for', async () => {
    serve('approved');
    expect(await screen.findByText(`Server ${SERVER_ID}`)).toBeInTheDocument();
    expect(screen.getByText('For Ben.')).toBeInTheDocument();
    expect(screen.getByText('For Ava.')).toBeInTheDocument();
    expect(screen.getAllByText('Age-restricted')).toHaveLength(1);
  });

  it('changes who one is for', async () => {
    const sent = record('put', `/servers/${SERVER_ID}/people`, 'discord.server.people_saved');
    serve('approved');
    await click(`Change: Server ${SERVER_ID}`);
    await click(`Change: who Server ${SERVER_ID} is for`);
    const who = within(screen.getByRole('group', { name: 'Who it is for' }));
    await userEvent.click(who.getByLabelText('Ava'));
    await userEvent.click(who.getByLabelText('Ben'));
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([{ user_ids: [1] }]);
    });
  });

  it('removes an approval after asking', async () => {
    const sent = record('delete', '/servers/:id', 'discord.server.removed');
    serve('approved');
    await click('Change: Gaming Hub');
    await click('Remove the approval for Gaming Hub');
    const dialog = await screen.findByRole('dialog', {
      name: 'Remove the approval for Gaming Hub?',
    });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(sent).toEqual([{ id: NAMED.server_id }]);
    });
  });

  it('links each to it in Discord', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          admin_links: {
            ...meta.admin_links,
            discord: { server: 'https://discord.com/channels/{id}' },
          },
        }),
      ),
    );
    serve('approved');
    expect(await screen.findByRole('link', { name: 'Gaming Hub' })).toHaveAttribute(
      'href',
      'https://discord.com/channels/1000000000000000002',
    );
  });
});

describe('requests', () => {
  it.each([
    ['Approve Pixel Club for Ava', 'approve'],
    ['Decline Pixel Club', 'decline'],
  ])('are answered for the child who asked: %s', async (button, action) => {
    const sent = record('post', '/requests/7/decision', 'discord.server.approved');
    serve('waiting', { requests: [REQUEST] });
    expect(await screen.findByText('Pixel Club')).toBeInTheDocument();
    expect(screen.getByText('Age-restricted')).toBeInTheDocument();
    expect(screen.getByText(/^Ava asked/)).toBeInTheDocument();
    await click(button);
    await waitFor(() => {
      expect(sent).toEqual([{ action }]);
    });
  });

  it('can only be declined without a child', async () => {
    serve('waiting', {
      requests: [{ ...REQUEST, requester: { user_id: null, device_id: 3, name: 'Tablet' } }],
    });
    expect(await screen.findByRole('button', { name: /^Approve/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /^Decline/ })).toBeEnabled();
  });
});

describe('the children', () => {
  it('says how it is for each, and turns it on', async () => {
    const sent = record('put', '/people/3', 'discord.person.saved');
    serve('children', { people: [CONNECTED, BEN, CHLOE] });
    expect(
      await screen.findByText(
        "On. 1 server approved. Discord account connected. In 1 server you haven't approved.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        'On. 0 servers approved. No Discord account connected. None of their devices is ready.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Off. Discord isn't checked.")).toBeInTheDocument();
    await click('Turn on for Chloe');
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('lists the servers a connected child is in, the ones not approved first', async () => {
    const sent = record('post', `/servers/${SERVER_ID}/approvals`, 'discord.server.approved');
    serve('children', { people: [CONNECTED] });
    await click('Change: Ava');
    expect(screen.getByText(/Connected as pixelfan/)).toBeInTheDocument();
    const servers = within(
      screen.getByRole('list', { name: 'Discord servers of Ava' }),
    ).getAllByRole('listitem');
    expect(servers.map((item) => item.textContent)).toEqual([
      expect.stringMatching(/^Robotics Club.*Not approved\. In since/),
      expect.stringMatching(/^Gaming Hub.*Approved\. In since/),
      expect.stringMatching(/^Art Corner.*Left .*The approval is kept/),
    ]);
    await click('Approve Robotics Club for Ava');
    await waitFor(() => {
      expect(sent).toEqual([{ user_ids: [1] }]);
    });
  });

  it('says how an account is connected while there is none', async () => {
    serve('children');
    await click('Change: Ava');
    expect(screen.getByText(/connects their Discord account from the Kids/)).toBeVisible();
  });

  it('disconnects an account after the admin agrees', async () => {
    const sent = record('delete', '/people/:id/account', 'discord.account.disconnected');
    serve('children', {
      people: [{ ...CONNECTED, account: { ...ACCOUNT, reconnect_needed: true } }],
    });
    expect(
      await screen.findByText(/Their Discord account needs connecting again/),
    ).toBeInTheDocument();
    await click('Change: Ava');
    await click("Disconnect Ava's Discord account");
    const dialog = await screen.findByRole('dialog', { name: "Disconnect Ava's Discord account?" });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => {
      expect(sent).toEqual([{ id: '1' }]);
    });
  });

  it('still shows the account of a child it is off for', async () => {
    serve('children', { people: [{ ...CONNECTED, enabled: false }] });
    await click('Their servers: Discord servers of Ava');
    const dialog = within(await screen.findByRole('dialog', { name: 'Discord servers of Ava' }));
    expect(dialog.getByText(/Connected as pixelfan/)).toBeInTheDocument();
    expect(dialog.getByRole('button', { name: /^Disconnect/ })).toBeEnabled();
  });
});

describe('the setup', () => {
  it('takes the app details and the bot token write-only and never shows them', async () => {
    const details = record('put', '/credentials', 'discord.credentials.saved');
    const token = record('put', '/bot-token', 'discord.bot_token.saved');
    serve('setup');
    await click('Change: Discord app details');
    // What to enter at Discord is beside them.
    expect(
      screen.getByText('https://optigate.home/kids/api/v1/discord/connected'),
    ).toBeInTheDocument();
    const secret = screen.getByLabelText('Client Secret');
    expect(secret).toHaveAttribute('type', 'password');
    await userEvent.type(screen.getByLabelText('Client ID'), '123');
    await userEvent.type(secret, 'secret-value');
    await click('Save');
    await waitFor(() => {
      expect(details).toEqual([{ client_id: '123', client_secret: 'secret-value' }]);
    });
    await waitFor(() => {
      expect(secret).toHaveValue('');
    });

    await click('Change: Bot token');
    const field = screen.getByLabelText('Bot token');
    expect(field).toHaveAttribute('type', 'password');
    await userEvent.type(field, 'secret-token-value');
    await click('Save and check');
    await waitFor(() => {
      expect(token).toEqual([{ token: 'secret-token-value' }]);
    });
    await waitFor(() => {
      expect(field).toHaveValue('');
    });
  });

  it('removes what is saved, after asking about the app details', async () => {
    const details = record('delete', '/credentials', 'discord.credentials.removed');
    const token = record('delete', '/bot-token', 'discord.bot_token.removed');
    serve('setup', { credentials_set: true, bot_token_set: true });
    await click('Change: Discord app details');
    await click('Remove Client ID and Secret');
    const dialog = await screen.findByRole('dialog', { name: 'Remove the Client ID and Secret?' });
    expect(details).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(details).toHaveLength(1);
    });
    await click('Change: Bot token');
    await click('Remove bot token');
    await waitFor(() => {
      expect(token).toHaveLength(1);
    });
  });
});
