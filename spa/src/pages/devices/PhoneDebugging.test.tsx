import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneDebuggingCard } from './PhoneDebugging';

const UNTIL = '2026-11-23T20:40:00Z';

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' } });

const renderCard = ({
  until = null,
  reported = null,
  remote = false,
}: { until?: string | null; reported?: boolean | null; remote?: boolean } = {}) =>
  renderPage(
    <PhoneDebuggingCard
      deviceId={1}
      name="Alex's phone"
      until={until}
      reported={reported}
      remote={remote}
    />,
  );

describe('PhoneDebuggingCard', () => {
  it('turns it on for an hour after a warning', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/debugging', async ({ request }) => {
        sent.push(await request.json());
        return notice('managed.debugging.on');
      }),
    );
    renderCard();

    expect(screen.getByText(/locks it again on its own/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on for 1 hour' }));
    const confirm = await screen.findByRole('dialog', {
      name: "Turn on USB debugging on Alex's phone?",
    });
    expect(within(confirm).getByText(/anyone with a computer/)).toBeInTheDocument();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Turn on for 1 hour' }));

    await waitFor(() => {
      expect(sent).toEqual([{ on: true }]);
    });
  });

  it("can't be turned on from away", () => {
    renderCard({ remote: true });

    expect(screen.getByRole('button', { name: 'Turn on for 1 hour' })).toBeDisabled();
  });

  it('while on shows the end, what the phone said, and turns off at once', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/debugging', async ({ request }) => {
        sent.push(await request.json());
        return notice('managed.debugging.off');
      }),
    );
    renderCard({ until: UNTIL, reported: true });

    expect(screen.getByText(/On until/)).toBeInTheDocument();
    expect(screen.getByText('The phone says USB debugging is open.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn off now' }));

    await waitFor(() => {
      expect(sent).toEqual([{ on: false }]);
    });
  });

  it('warns when the phone says it is open with no window', () => {
    renderCard({ reported: true });

    expect(screen.getByText(/still open, but no window is/)).toBeInTheDocument();
  });
});
