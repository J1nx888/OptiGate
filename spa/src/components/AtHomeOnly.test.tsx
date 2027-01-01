import Button from '@mui/material/Button';
import { act, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';

import { useAuthStore } from '@/auth/authStore';
import { AwayCard } from '@/pages/devices/AwayCard';
import { meta, session } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { SectionCard } from './SectionCard';
import { TopBar } from './shell/TopBar';

const AT_HOME_ONLY = "Only from the home network: this can't be changed from away from home.";

function serveRemote(remote: boolean) {
  server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, remote })));
}

/** Signed in from an admin phone that is away from home now. */
function renderAway(element: ReactElement) {
  serveRemote(true);
  const utils = renderPage(element);
  act(() => {
    useAuthStore.getState().setSession({ ...session, remote: true, admin_phone: "Sam's phone" });
  });
  return utils;
}

function card() {
  return (
    <SectionCard title="Admin login" atHomeOnly>
      <Button>Save</Button>
    </SectionCard>
  );
}

describe('managing from an admin phone (internal #247)', () => {
  it('leaves an at-home-only card alone at home', () => {
    renderPage(card());

    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
    expect(screen.queryByText(AT_HOME_ONLY)).toBeNull();
  });

  it('greys out an at-home-only card away from home and says why', () => {
    renderAway(card());

    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(screen.getByText(AT_HOME_ONLY)).toBeInTheDocument();
  });

  it('lifts the greying when the phone comes home, without a reload', async () => {
    const { queryClient } = renderAway(card());
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

    serveRemote(false);
    await act(async () => {
      await queryClient.invalidateQueries();
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
    });
    expect(screen.queryByText(AT_HOME_ONLY)).toBeNull();
  });

  it('shows no badge at home', () => {
    renderPage(<TopBar />);

    expect(screen.queryByText('Away from home')).toBeNull();
  });

  it('shows the badge when signed in from away', () => {
    renderAway(<TopBar />);

    expect(screen.getByText('Away from home')).toBeInTheDocument();
  });

  it('disables protecting a device and a new QR code away from home, but not turning it off', () => {
    const peer = {
      device_id: 1,
      label: "Alex's phone",
      mac_address: 'aa:bb:cc:dd:ee:01',
      address: '10.214.0.2',
      status: 'connected' as const,
      status_changed_at: '2026-11-03T12:00:00Z',
      last_handshake_at: '2026-11-03T12:00:00Z',
      at_home: false,
      alerted_at: null,
      protection: null,
      acknowledged_at: null,
    };
    renderAway(
      <AwayCard
        deviceId={1}
        name="Alex's phone"
        away={{ enabled: true, peer, managed: null, app_ready: false }}
        onEnrol={() => undefined}
      />,
    );

    expect(screen.getByRole('button', { name: 'New QR code' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Turn off' })).toBeEnabled();
    expect(screen.getByText(AT_HOME_ONLY)).toBeInTheDocument();
  });
});
