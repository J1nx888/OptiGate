import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import type { LocationState, ManagedLocation } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneLocationSection } from './PhoneLocation';

const OFF: ManagedLocation = { sharing: false, unlocked: false };
const LOCKED: ManagedLocation = { sharing: true, unlocked: false };

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' } });

const renderSection = (
  location: ManagedLocation,
  { state = null, remote = false }: { state?: LocationState | null; remote?: boolean } = {},
) =>
  renderPage(
    <PhoneLocationSection
      deviceId={1}
      name="Alex's phone"
      location={location}
      state={state}
      remote={remote}
    />,
  );

/** The box's `locating` flag, which a test moves the way the device page's refreshes would. */
let setBoxLocating: (locating: boolean) => void = () => undefined;

function LocatingHarness() {
  const [locating, setLocating] = useState(false);
  setBoxLocating = setLocating;
  return (
    <PhoneLocationSection
      deviceId={1}
      name="Alex's phone"
      location={{ ...LOCKED, locating }}
      state="sharing"
      remote
    />
  );
}

describe('PhoneLocationSection', () => {
  it('Locate now waits for the phone, then shows its position once', async () => {
    let asks = 0;
    let looks = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/location/locate', () => {
        asks += 1;
        return notice('managed.location.locating');
      }),
      http.post('/api/v1/devices/1/managed/location/view', () => {
        looks += 1;
        return HttpResponse.json({
          position: {
            latitude: 51.5007292,
            longitude: -0.1246254,
            accuracy_m: 6,
            fixed_at: new Date().toISOString(),
            received_at: new Date().toISOString(),
            provider: 'gps',
          },
        });
      }),
    );
    renderPage(<LocatingHarness />);

    await userEvent.click(screen.getByRole('button', { name: 'Locate now' }));

    expect(await screen.findByText(/Waiting for the phone to answer/)).toBeInTheDocument();
    expect(asks).toBe(1);
    expect(screen.getByRole('button', { name: 'Locate now' })).toBeDisabled();
    act(() => {
      setBoxLocating(true);
    });
    expect(looks).toBe(0);
    act(() => {
      setBoxLocating(false);
    });

    expect(await screen.findByText('51.50073, -0.12463, within about 6 m')).toBeInTheDocument();
    expect(looks).toBe(1);
    expect(screen.queryByText(/Waiting for the phone to answer/)).toBeNull();
  });

  it('turns sharing on after asking, locked on', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/location', async ({ request }) => {
        sent.push(await request.json());
        return notice('managed.location.on');
      }),
    );
    renderSection(OFF);

    expect(screen.getByText(/Positions stay on the box for 14 days/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on location sharing' }));
    const confirm = await screen.findByRole('dialog', { name: "Share where Alex's phone is?" });
    await userEvent.click(
      within(confirm).getByRole('button', { name: 'Turn on location sharing' }),
    );

    await waitFor(() => {
      expect(sent).toEqual([{ sharing: true, unlocked: false }]);
    });
  });

  it("can't be turned on from away", () => {
    renderSection(OFF, { remote: true });

    expect(screen.getByRole('button', { name: 'Turn on location sharing' })).toBeDisabled();
  });

  it('shows the position only when asked, with a link to Google Maps', async () => {
    let looks = 0;
    server.use(
      http.post('/api/v1/devices/1/managed/location/view', () => {
        looks += 1;
        return HttpResponse.json({
          position: {
            latitude: 51.5007292,
            longitude: -0.1246254,
            accuracy_m: 18,
            fixed_at: new Date().toISOString(),
            received_at: new Date().toISOString(),
            provider: 'fused',
          },
        });
      }),
    );
    renderSection(LOCKED, { state: 'sharing', remote: true });

    expect(looks).toBe(0);
    await userEvent.click(screen.getByRole('button', { name: 'Show last position' }));

    expect(await screen.findByText('51.50073, -0.12463, within about 18 m')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: 'Open in Google Maps' });
    expect(link).toHaveAttribute(
      'href',
      'https://www.google.com/maps/search/?api=1&query=51.5007292%2C-0.1246254',
    );
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(looks).toBe(1);
    expect(screen.getByRole('button', { name: 'Turn off location sharing' })).toBeDisabled();

    await userEvent.click(screen.getByRole('button', { name: 'Hide' }));
    expect(screen.queryByRole('link', { name: 'Open in Google Maps' })).toBeNull();
  });

  it('calls out an old position', async () => {
    server.use(
      http.post('/api/v1/devices/1/managed/location/view', () =>
        HttpResponse.json({
          position: {
            latitude: 1,
            longitude: 2,
            accuracy_m: 30,
            fixed_at: '2026-01-01T00:00:00Z',
            received_at: '2026-01-01T00:00:00Z',
            provider: 'network',
          },
        }),
      ),
    );
    renderSection(LOCKED);

    await userEvent.click(screen.getByRole('button', { name: 'Show last position' }));

    expect(await screen.findByText(/This position is old/)).toBeInTheDocument();
  });

  it('says when the phone has no position yet', async () => {
    server.use(
      http.post('/api/v1/devices/1/managed/location/view', () =>
        HttpResponse.json({ position: null }),
      ),
    );
    renderSection(LOCKED, { state: 'waiting' });

    expect(screen.getByText(/finding its first position/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show last position' }));

    expect(await screen.findByText(/No position yet/)).toBeInTheDocument();
  });

  it('says when Location is off on the phone', () => {
    renderSection({ sharing: true, unlocked: true }, { state: 'location_off' });

    expect(screen.getByText(/Location is turned off on the phone/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Lock Location on' })).toBeInTheDocument();
  });

  it('turns sharing off after asking', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/location', async ({ request }) => {
        sent.push(await request.json());
        return notice('managed.location.off');
      }),
    );
    renderSection(LOCKED);

    await userEvent.click(screen.getByRole('button', { name: 'Turn off location sharing' }));
    const confirm = await screen.findByRole('dialog', {
      name: "Stop sharing where Alex's phone is?",
    });
    await userEvent.click(
      within(confirm).getByRole('button', { name: 'Turn off location sharing' }),
    );

    await waitFor(() => {
      expect(sent).toEqual([{ sharing: false, unlocked: false }]);
    });
  });
});
