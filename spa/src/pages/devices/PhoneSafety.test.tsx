import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyCheckerState } from '@/api/endpoints/health';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneSafetySection, type SafetyReport } from './PhoneSafety';

const notice = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'Done.', params: {}, level: 'success' } });

const renderSection = ({
  scanning = false,
  report = null,
  remote = false,
  checker,
}: {
  scanning?: boolean;
  report?: SafetyReport | null;
  remote?: boolean;
  checker?: SafetyCheckerState;
} = {}) =>
  renderPage(
    <PhoneSafetySection
      deviceId={1}
      name="Alex's phone"
      scanning={scanning}
      checker={checker}
      report={report}
      remote={remote}
    />,
  );

const sentTo = (sent: unknown[]) => {
  server.use(
    http.put('/api/v1/devices/1/managed/safety', async ({ request }) => {
      const body = (await request.json()) as { scanning: boolean };
      sent.push(body);
      return notice(body.scanning ? 'managed.safety.on' : 'managed.safety.off');
    }),
  );
};

describe('PhoneSafetySection', () => {
  it.each([
    ['stopped', /The box's own checker isn't running/],
    ['left_out', /This box doesn't have the checker/],
  ] as const)('says what is not checked while the checker is %s', (checker, text) => {
    renderSection({ scanning: true, checker });

    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See Health' })).toHaveAttribute(
      'href',
      '/system?tab=health#safety-checker',
    );
  });

  it.each([
    [true, 'running'],
    [false, 'left_out'],
  ] as const)('says nothing of the checker (scanning %s, checker %s)', (scanning, checker) => {
    renderSection({ scanning, checker });

    expect(screen.queryByRole('link', { name: 'See Health' })).not.toBeInTheDocument();
  });

  it('turns it on after saying what it does', async () => {
    const sent: unknown[] = [];
    sentTo(sent);
    renderSection({ report: { state: 'off', reasons: [], found: null, models: [] } });

    expect(
      screen.getByText(/for its words, only after a stricter check. Every other picture stays/),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    const confirm = await screen.findByRole('dialog', {
      name: "Turn on safety scanning for Alex's phone?",
    });
    expect(within(confirm).getByText(/The child isn't told/)).toBeInTheDocument();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Turn on' }));

    await waitFor(() => {
      expect(sent).toEqual([{ scanning: true }]);
    });
  });

  it('turns off at once', async () => {
    const sent: unknown[] = [];
    sentTo(sent);
    renderSection({
      scanning: true,
      report: { state: 'waiting', reasons: [], found: null, models: [] },
    });

    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));

    await waitFor(() => {
      expect(sent).toEqual([{ scanning: false }]);
    });
  });

  it("can't be changed from away", () => {
    renderSection({ scanning: true, remote: true });

    expect(screen.getByRole('button', { name: 'Turn off' })).toBeDisabled();
  });

  it('shows the access in place', () => {
    renderSection({
      scanning: true,
      report: { state: 'waiting', reasons: [], found: null, models: [] },
    });

    expect(screen.getByText(/has access to its photos and videos, locked/)).toBeInTheDocument();
  });

  it('says when the phone has not heard yet, either way', () => {
    const { unmount } = renderSection({
      scanning: true,
      report: { state: 'off', reasons: [], found: null, models: [] },
    });
    expect(screen.getByText(/hasn't turned it on yet/)).toBeInTheDocument();
    unmount();

    renderSection({
      scanning: false,
      report: { state: 'waiting', reasons: [], found: null, models: [] },
    });
    expect(screen.getByText(/hasn't turned it off yet/)).toBeInTheDocument();
  });

  it('shows a failed grant as an error', () => {
    renderSection({
      scanning: true,
      report: { state: 'no_permission', reasons: [], found: null, models: [] },
    });

    expect(screen.getByRole('alert')).toHaveTextContent(/couldn't give OptiGate access/);
  });

  it('says why scanning is degraded', () => {
    renderSection({
      scanning: true,
      report: { state: 'degraded', reasons: ['no_all_files'], found: null, models: [] },
    });

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent(/limited/);
    expect(within(alert).getByText(/All-files access is off/)).toBeInTheDocument();
    expect(within(alert).getByRole('link', { name: 'How to fix it' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home/phone-setup#fix',
    );
  });

  it('offers the setup guide only for what a computer gives back', () => {
    renderSection({
      scanning: true,
      report: { state: 'degraded', reasons: ['model_failed'], found: null, models: [] },
    });

    expect(within(screen.getByRole('alert')).queryByRole('link')).toBeNull();
  });

  it('names an app too old to know it', () => {
    renderSection({
      scanning: false,
      report: { state: null, reasons: [], found: null, models: [] },
    });

    expect(screen.getByText(/doesn't know safety scanning yet/)).toBeInTheDocument();
  });

  it('says nothing about the phone before its first check-in', () => {
    renderSection({ scanning: true, report: null });

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByText(/hasn't turned it/)).not.toBeInTheDocument();
  });

  it('says how many new photos wait and how many went unchecked (internal #534 slice 2b)', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'waiting',
        reasons: [],
        found: { waiting: 3, oldestFoundMs: Date.UTC(2026, 10, 26, 15), vanished: 1, checked: 0 },
        models: [],
      },
    });

    expect(screen.getByText(/3 new photos and videos wait to be checked/)).toBeInTheDocument();
    expect(screen.getByText(/1 was deleted before it could be checked/)).toBeInTheDocument();
  });

  it.each([true, false])(
    "says which alerts haven't reached the box, with scanning %s (internal #819)",
    (scanning) => {
      renderSection({
        scanning,
        report: {
          state: scanning ? 'scanning' : 'off',
          reasons: [],
          found: null,
          models: [],
          unsent: { count: 2, sinceMs: Date.UTC(2026, 10, 26, 15) },
        },
      });

      expect(screen.getByRole('alert')).toHaveTextContent(
        /^2 safety alerts on the phone haven't reached OptiGate, the oldest since .*2026/,
      );
    },
  );

  it('says how many photos were checked, and that none waits (internal #534 slice 2d)', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'scanning',
        reasons: [],
        found: { waiting: 0, oldestFoundMs: null, vanished: 0, checked: 5 },
        models: [],
      },
    });

    expect(
      screen.getByText(/5 photos checked since it was turned on\. None waits to be checked\./),
    ).toBeInTheDocument();
    expect(screen.queryByText(/No new photos/)).not.toBeInTheDocument();
  });

  it('says what was checked and what still waits', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'scanning',
        reasons: [],
        found: { waiting: 2, oldestFoundMs: Date.UTC(2026, 10, 28, 3), vanished: 0, checked: 1 },
        models: [],
      },
    });

    expect(
      screen.getByText(/1 photo checked since it was turned on\. 2 new photos and videos wait/),
    ).toBeInTheDocument();
  });

  it.each([
    [
      { total: 3000, left: 1200, waiting: 'charging' as const },
      /1200 of 3000 photos .* the next time the phone charges/,
    ],
    [{ total: 3000, left: 1200, waiting: null }, /1200 of 3000 photos .* being checked now/],
    [
      { total: 3000, left: 5, waiting: 'room' as const },
      /5 of 3000 photos .* have reached this box/,
    ],
    [
      { total: 3000, left: 0, waiting: null },
      /all 3000 photos that were already on the phone are checked/,
    ],
    [{ total: 0, left: 0, waiting: null }, /there were no photos on the phone from then/],
  ])('says how far the 60-day scan is (slice 3e)', (setup, text) => {
    renderSection({
      scanning: true,
      report: { state: 'scanning', reasons: [], found: null, models: [], setup },
    });

    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it('says nothing of the 60-day scan from an app before it', () => {
    renderSection({
      scanning: true,
      report: { state: 'scanning', reasons: [], found: null, models: [], setup: null },
    });

    expect(screen.queryByText(/last 60 days/)).not.toBeInTheDocument();
  });

  it('says what each reader read, and which read nothing yet (internal #535, 11.3)', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'scanning',
        reasons: [],
        found: null,
        models: [],
        reads: [
          { reader: 'sms', count: 12, last_ms: Date.UTC(2026, 11, 4, 20, 0) },
          { reader: 'screen', count: 0, last_ms: null },
        ],
      },
    });

    expect(screen.getByText(/counts only, never the words/)).toBeInTheDocument();
    expect(screen.getByText(/^Texts \(SMS\): 12, the last /)).toBeInTheDocument();
    expect(
      screen.getByText(
        "Texts on Google Messages' screen (RCS, and what the child sends): none yet.",
      ),
    ).toBeInTheDocument();
  });

  it('says nothing of reads from an app before them, or while scanning is off', () => {
    const reads = [{ reader: 'sms' as const, count: 1, last_ms: 5 }];
    const { unmount } = renderSection({
      scanning: true,
      report: { state: 'scanning', reasons: [], found: null, models: [], reads: [] },
    });

    expect(screen.queryByText(/never the words/)).not.toBeInTheDocument();
    unmount();

    renderSection({
      scanning: false,
      report: { state: 'off', reasons: [], found: null, models: [], reads },
    });

    expect(screen.queryByText(/never the words/)).not.toBeInTheDocument();
  });

  it('says when nothing new was found', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'waiting',
        reasons: [],
        found: { waiting: 0, oldestFoundMs: null, vanished: 0, checked: 0 },
        models: [],
      },
    });

    expect(screen.getByText('No new photos or videos since it was turned on.')).toBeInTheDocument();
  });

  it('says how each model stands, and why one failed (internal #534 slice 2c)', () => {
    renderSection({
      scanning: true,
      report: {
        state: 'degraded',
        reasons: ['model_failed'],
        found: null,
        models: [
          { model: 'marqo', state: 'ready', reason: null, received: null, size: null },
          { model: 'nudenet', state: 'failed', reason: 'self_check', received: null, size: null },
          {
            model: 'siglip',
            state: 'downloading',
            reason: null,
            received: 48 * 1024 * 1024,
            size: 96 * 1024 * 1024,
          },
          { model: 'hap', state: 'checking', reason: null, received: null, size: null },
        ],
      },
    });

    expect(screen.getByText(/A model failed its check on the phone/)).toBeInTheDocument();
    expect(screen.getByText('Nudity check (Marqo): ready')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Body check (NudeNet): failed, it gave the wrong answers on its test picture',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Scene check (SigLIP): downloading from this box, 48 of 96 MB'),
    ).toBeInTheDocument();
    expect(screen.getByText('Word check (Granite Guardian): being checked')).toBeInTheDocument();
  });

  it('says nothing found while scanning is off', () => {
    renderSection({
      scanning: false,
      report: {
        state: 'off',
        reasons: [],
        found: { waiting: 0, oldestFoundMs: null, vanished: 0, checked: 0 },
        models: [],
      },
    });

    expect(screen.queryByText(/No new photos/)).not.toBeInTheDocument();
  });
});
