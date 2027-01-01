import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AdminPhonesView } from '@/api/endpoints/adminPhones';
import { useAuthStore } from '@/auth/authStore';
import { meta, session } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { OwnPhonesCard } from './OwnPhonesCard';

const READY = { away_on: true, endpoint_set: true, alerts_set: true, dashboard_reachable: true };
const SAM = {
  id: 1,
  name: "Sam's phone",
  address: '10.214.0.254',
  created_at: '2026-11-07T20:00:00Z',
  last_handshake_at: '2026-11-07T21:00:00Z',
  at_home: true,
  last_sign_in_at: '2026-11-07T21:00:00Z',
};
const CONFIG = '[Interface]\nPrivateKey = example-private-key\n';

function serve(view: Partial<AdminPhonesView>) {
  server.use(
    http.get('/api/v1/admin-phones', () =>
      HttpResponse.json({
        enabled: false,
        ready: READY,
        address: 'https://192.168.1.200:8787',
        phones: [],
        ...view,
      }),
    ),
  );
}

const issued = () =>
  HttpResponse.json({
    notice: { code: 'admin_phones.qr_ready', text: 'Scan the code.', params: {}, level: 'success' },
    id: 1,
    address: '10.214.0.254',
    dashboard: 'https://192.168.1.200:8787',
    config: CONFIG,
    qr: 'data:image/svg+xml;base64,PHN2Zy8+',
  });

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' } });

const change = async (what: string) => {
  await userEvent.click(await screen.findByRole('button', { name: `Change: ${what}` }));
};
const SWITCH = 'Open this dashboard from your phones';

function signInFromAway() {
  server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, remote: true })));
  act(() => {
    useAuthStore.getState().setSession({ ...session, remote: true, admin_phone: "Sam's phone" });
  });
}

describe('OwnPhonesCard (internal #247)', () => {
  it('lists what is still needed and keeps the switch off until everything is ready', async () => {
    serve({ ready: { ...READY, alerts_set: false } });
    renderPage(<OwnPhonesCard />);

    await change(SWITCH);
    const needs = await screen.findByRole('list', { name: 'What your own phones need' });
    expect(within(needs).getByText(/Still needed: Alerts are set up/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: SWITCH })).toBeDisabled();
  });

  it('turns them on', async () => {
    let called = false;
    serve({});
    server.use(
      http.post('/api/v1/admin-phones/on', () => {
        called = true;
        return notice('admin_phones.turned_on');
      }),
    );
    renderPage(<OwnPhonesCard />);

    await change(SWITCH);
    await userEvent.click(screen.getByRole('checkbox', { name: SWITCH }));

    await waitFor(() => {
      expect(called).toBe(true);
    });
  });

  it('adds a phone and shows its code once, with the bookmark', async () => {
    let sent: unknown;
    serve({ enabled: true });
    server.use(
      http.post('/api/v1/admin-phones', async ({ request }) => {
        sent = await request.json();
        return issued();
      }),
    );
    const { queryClient } = renderPage(<OwnPhonesCard />);

    await userEvent.click(await screen.findByRole('button', { name: 'Add your phone' }));
    const add = await screen.findByRole('dialog', { name: 'Add your phone' });
    await userEvent.type(within(add).getByLabelText(/Name/), "Sam's phone");
    await userEvent.click(within(add).getByRole('button', { name: 'Add' }));

    const qr = await screen.findByRole('dialog', { name: "Scan this on Sam's phone" });
    expect(sent).toEqual({ name: "Sam's phone" });
    expect(
      within(qr).getByText(
        /Bookmark https:\/\/192\.168\.1\.200:8787, the same address as on the home network/,
      ),
    ).toBeInTheDocument();
    await userEvent.click(within(qr).getByRole('button', { name: 'Done' }));
    expect(screen.queryByText(/example-private-key/)).toBeNull();
    // The private key isn't kept in the mutation cache either (internal #463).
    const cached = () =>
      JSON.stringify(
        queryClient
          .getMutationCache()
          .getAll()
          .map((m) => m.state.data),
      );
    await waitFor(() => {
      expect(cached()).not.toContain('example-private-key');
    });
  });

  it('asks for a name before adding', async () => {
    serve({ enabled: true });
    renderPage(<OwnPhonesCard />);

    await userEvent.click(await screen.findByRole('button', { name: 'Add your phone' }));
    const add = await screen.findByRole('dialog', { name: 'Add your phone' });
    await userEvent.click(within(add).getByRole('button', { name: 'Add' }));

    expect(within(add).getByText('Give the phone a name.')).toBeInTheDocument();
  });

  it('shows each phone and removes one after asking', async () => {
    let removed = false;
    serve({ enabled: true, phones: [SAM] });
    server.use(
      http.delete('/api/v1/admin-phones/1', () => {
        removed = true;
        return notice('admin_phones.removed');
      }),
    );
    renderPage(<OwnPhonesCard />);

    expect(
      await screen.findByText('Opens this dashboard from anywhere. At home.'),
    ).toBeInTheDocument();
    await change("Sam's phone");
    await userEvent.click(screen.getByRole('button', { name: "Remove Sam's phone" }));
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }));

    await waitFor(() => {
      expect(removed).toBe(true);
    });
  });

  it('a phone opens nothing while Away from home is off', async () => {
    serve({ enabled: true, ready: { ...READY, away_on: false }, phones: [SAM] });
    renderPage(<OwnPhonesCard />);

    expect(
      await screen.findByText("Can't open this dashboard while Away from home is off."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Opens this dashboard from anywhere/)).toBeNull();
  });

  it('away from home, can remove phones and turn off but not add one or make a new code', async () => {
    serve({ enabled: true, phones: [SAM] });
    renderPage(<OwnPhonesCard />);
    signInFromAway();

    await change("Sam's phone");
    await change(SWITCH);
    expect(screen.getByRole('button', { name: "New QR code for Sam's phone" })).toBeDisabled();
    expect(screen.getByRole('button', { name: "Remove Sam's phone" })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Add your phone' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Remove all of your phones' })).toBeEnabled();
    expect(screen.getByRole('checkbox', { name: SWITCH })).toBeEnabled();
  });
});
