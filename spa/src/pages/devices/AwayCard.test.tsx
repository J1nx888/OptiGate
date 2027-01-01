import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import type { DeviceAway, ManagedPhone } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AwayCard } from './AwayCard';
import { EnrolmentDialog } from './ManagedPhone';
import { managedPhone, peer } from './phoneFixtures';

const CONFIG = '[Interface]\nPrivateKey = example-private-key\n';

const issued = () =>
  HttpResponse.json({
    notice: { code: 'away.qr_ready', text: 'Scan the code.', params: {}, level: 'success' },
    address: '10.214.0.2',
    config: CONFIG,
    qr: 'data:image/svg+xml;base64,PHN2Zy8+',
  });

/** The device page's answer, as far as the enrolment dialog reads it. */
const deviceAway = (managed: ManagedPhone | null) =>
  HttpResponse.json({ away: { enabled: true, peer: null, managed, app_ready: true } });

/** The card and the enrolment dialog its page opens. */
function CardWithDialog({ away }: { away: DeviceAway }) {
  const [enrolling, setEnrolling] = useState(false);
  return (
    <>
      <AwayCard
        deviceId={1}
        name="Alex's phone"
        away={away}
        onEnrol={() => {
          setEnrolling(true);
        }}
      />
      {enrolling && (
        <EnrolmentDialog
          deviceId={1}
          name="Alex's phone"
          appReady={away.app_ready}
          onClose={() => {
            setEnrolling(false);
          }}
        />
      )}
    </>
  );
}

const renderCard = (away: Omit<DeviceAway, 'app_ready'>, appReady = true) =>
  renderPage(<CardWithDialog away={{ ...away, app_ready: appReady }} />);

describe('AwayCard', () => {
  it('points to the household switch while the feature is off', () => {
    renderCard({ enabled: false, peer: null, managed: null });

    expect(screen.getByText(/Away from home is off for the household/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Away from home' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home',
    );
    expect(screen.queryByRole('button', { name: 'Turn on' })).toBeNull();
  });

  it('a device last connected is not protected while the feature is off', () => {
    renderCard({ enabled: false, peer: peer({ status: 'connected' }), managed: null });

    expect(screen.getByText('Protection is off')).toBeInTheDocument();
    expect(screen.queryByText('Connected')).toBeNull();
    expect(screen.getByText(/Away from home is off for the household/)).toBeInTheDocument();
  });

  it('the VPN-only setup shows the QR code once, and closing forgets the setup', async () => {
    server.use(http.post('/api/v1/devices/1/away', issued));
    renderCard({ enabled: true, peer: null, managed: null });

    await userEvent.click(screen.getByRole('button', { name: /^VPN only/ }));

    const dialog = await screen.findByRole('dialog', { name: "Scan this on Alex's phone" });
    expect(within(dialog).getByRole('img', { name: /QR code/ })).toHaveAttribute(
      'src',
      'data:image/svg+xml;base64,PHN2Zy8+',
    );
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show as text' }));
    expect(within(dialog).getByLabelText('VPN setup')).toHaveValue(CONFIG);

    await userEvent.click(within(dialog).getByRole('button', { name: 'Done' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(document.body).not.toHaveTextContent('example-private-key');
  });

  it('the setup steps keep power saving, data saver and a random MAC from getting in the way', async () => {
    server.use(http.post('/api/v1/devices/1/away', issued));
    renderCard({ enabled: true, peer: null, managed: null });

    await userEvent.click(screen.getByRole('button', { name: /^VPN only/ }));

    const dialog = await screen.findByRole('dialog', { name: "Scan this on Alex's phone" });
    const steps = within(dialog)
      .getAllByRole('listitem')
      .map((item) => item.textContent);
    expect(steps).toHaveLength(6);
    expect(steps[3]).toMatch(/Battery and choose Unrestricted/);
    expect(steps[4]).toMatch(/Allow background data usage/);
    expect(steps[5]).toMatch(/MAC address type to Phone MAC/);
    expect(dialog).toHaveTextContent('Android runs one VPN at a time');
  });

  it('shows the status, where it is and an open alert', () => {
    renderCard({
      enabled: true,
      peer: peer({ status: 'not_seen', alerted_at: '2026-11-03T12:15:00Z' }),
      managed: null,
    });

    expect(screen.getByText('Not seen')).toBeInTheDocument();
    expect(screen.getByText(/It may be off or out of signal/)).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Away from home' });
    expect(table).toHaveTextContent('Away');
    expect(table).toHaveTextContent('A "not seen" alert was sent');
    expect(table).toHaveTextContent('10.214.0.2');
  });

  it('says a quiet phone at home is asleep or has its VPN off, and what to do', () => {
    renderCard({ enabled: true, peer: peer({ status: 'vpn_off' }), managed: null });

    expect(screen.getByText('Asleep or VPN off')).toBeInTheDocument();
    expect(screen.getByText(/the phone is asleep, or its VPN is off/)).toBeInTheDocument();
  });

  it('asks before making a new QR code or turning off', async () => {
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/devices/1/away/new-qr', () => {
        calls.push('new-qr');
        return issued();
      }),
      http.delete('/api/v1/devices/1/away', () => {
        calls.push('off');
        return HttpResponse.json({
          notice: { code: 'away.turned_off', text: 'Off.', params: {}, level: 'success' },
        });
      }),
    );
    renderCard({ enabled: true, peer: peer(), managed: null });

    await userEvent.click(screen.getByRole('button', { name: 'New QR code' }));
    const confirm = await screen.findByRole('dialog', { name: 'Make a new QR code?' });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Make a new code' }));
    const qr = await screen.findByRole('dialog', { name: "Scan this on Alex's phone" });
    await userEvent.click(within(qr).getByRole('button', { name: 'Done' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    const off = await screen.findByRole('dialog', { name: 'Turn off protection away from home?' });
    await userEvent.click(within(off).getByRole('button', { name: 'Turn off' }));

    await waitFor(() => {
      expect(calls).toEqual(['new-qr', 'off']);
    });
  });
  it('Turn on first shows the steps before scanning with the setup kit, and makes the one-time code only on Show the QR code (internal #493)', async () => {
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/devices/1/managed/enrolment', () => {
        calls.push('code');
        return HttpResponse.json({
          notice: { code: 'managed.code_ready', text: 'Scan.', params: {}, level: 'success' },
          qr: 'data:image/svg+xml;base64,PHN2Zy8+',
          expires_at: '2026-11-03T12:15:00Z',
        });
      }),
      http.post('/api/v1/devices/1/away', () => {
        calls.push('vpn');
        return issued();
      }),
      http.get('/api/v1/devices/1', () => {
        calls.push('device');
        return deviceAway(null);
      }),
    );
    renderCard({ enabled: true, peer: null, managed: null });

    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));

    const dialog = await screen.findByRole('dialog', {
      name: "Put the OptiGate app on Alex's phone",
    });
    expect(within(dialog).getAllByRole('listitem')).toHaveLength(4);
    expect(within(dialog).getByRole('link', { name: 'Download setup kit' })).toHaveAttribute(
      'href',
      '/api/v1/away-from-home/app/setup-kit',
    );
    expect(within(dialog).getByRole('link', { name: 'Phone setup guide' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home/phone-setup',
    );
    expect(within(dialog).queryByRole('img')).toBeNull();
    expect(calls).toEqual([]);

    await userEvent.click(within(dialog).getByRole('button', { name: 'Show the QR code' }));

    expect(await within(dialog).findByRole('img', { name: /enrolment code/ })).toHaveAttribute(
      'src',
      'data:image/svg+xml;base64,PHN2Zy8+',
    );
    expect(within(dialog).getAllByRole('listitem')).toHaveLength(3);
    expect(dialog).toHaveTextContent('remove Bark the same day');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Done' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    // The device is read only once the code is shown, waiting for the phone,
    // and again on Done so the page shows the phone however it ended.
    await waitFor(() => {
      expect(calls).toEqual(['code', 'device', 'device']);
    });
  });

  it('says the phone is set up as soon as it has scanned the code (rehearsal 2026-12-09)', async () => {
    server.use(
      http.post('/api/v1/devices/1/managed/enrolment', () =>
        HttpResponse.json({
          notice: { code: 'managed.code_ready', text: 'Scan.', params: {}, level: 'success' },
          qr: 'data:image/svg+xml;base64,PHN2Zy8+',
          expires_at: '2026-11-03T12:15:00Z',
        }),
      ),
      http.get('/api/v1/devices/1', () => deviceAway(managedPhone())),
    );
    renderCard({ enabled: true, peer: null, managed: null });

    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show the QR code' }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      "Alex's phone is set up: the OptiGate app manages it and protection is on.",
    );
    expect(within(dialog).queryByRole('img')).toBeNull();
  });

  it('a code that arrives after the dialog was closed is dropped, so opening it again starts at the steps', async () => {
    let answer: (value: Response) => void = () => undefined;
    server.use(
      http.post(
        '/api/v1/devices/1/managed/enrolment',
        () =>
          new Promise<Response>((resolve) => {
            answer = resolve;
          }),
      ),
    );
    renderCard({ enabled: true, peer: null, managed: null });

    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show the QR code' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    answer(
      HttpResponse.json({
        notice: { code: 'managed.code_ready', text: 'Scan.', params: {}, level: 'success' },
        qr: 'data:image/svg+xml;base64,PHN2Zy8+',
        expires_at: '2026-11-03T12:15:00Z',
      }),
    );

    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));

    const again = await screen.findByRole('dialog');
    expect(within(again).queryByRole('img')).toBeNull();
    expect(within(again).getByRole('button', { name: 'Show the QR code' })).toBeInTheDocument();
  });

  it('without an uploaded app the steps say to upload one instead of offering the kit, and closing makes no code', async () => {
    const calls: string[] = [];
    server.use(
      http.post('/api/v1/devices/1/managed/enrolment', () => {
        calls.push('code');
        return HttpResponse.json({});
      }),
    );
    renderCard({ enabled: true, peer: null, managed: null }, false);

    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));

    const dialog = await screen.findByRole('dialog', {
      name: "Put the OptiGate app on Alex's phone",
    });
    expect(within(dialog).queryByRole('link', { name: 'Download setup kit' })).toBeNull();
    expect(dialog).toHaveTextContent('upload it on Integrations > Away from home first');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Close' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(calls).toEqual([]);
  });

  it('a device with only the VPN can still be put under the app', () => {
    renderCard({ enabled: true, peer: peer(), managed: null });

    expect(screen.getByRole('button', { name: 'Manage this phone' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'New QR code' })).toBeInTheDocument();
  });
});
