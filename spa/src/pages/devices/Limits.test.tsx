import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import type { ManagedLimits } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { LimitsSection } from './Limits';

const MANAGED = '/api/v1/devices/1/managed';

const NOTICE = { notice: { code: 'limits.saved', text: 'Saved.', params: {}, level: 'success' } };

const GAME_LIMIT = {
  package: 'com.example.game',
  label: 'A Game',
  minutes: 30,
  used: 12,
  extra: 0,
};

const LIMITS: ManagedLimits = {
  days: [120, 120, 120, 120, 120, 240, 240],
  apps: [GAME_LIMIT],
  known: [
    { package: 'com.example.game', label: 'A Game', used: 12 },
    { package: 'com.example.chat', label: 'Chat', used: 0 },
  ],
  today: { date: '2026-11-09', minutes: 120, used: 45, extra: 0 },
  requests: [{ id: 7, package: null, label: null, created_at: '2026-11-09T20:00:00Z' }],
  answers: [],
  usage_access: true,
};

function capture(method: 'patch' | 'post', path: string) {
  const sent: unknown[] = [];
  server.use(
    http[method](path, async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json(NOTICE);
    }),
  );
  return sent;
}

describe('LimitsSection', () => {
  it('a newer answer shows its days, and an app being changed keeps its text', async () => {
    const newer = { ...LIMITS, days: [90, 120, 120, 120, 120, 240, 240] };
    const sent = capture('patch', `${MANAGED}/limits`);
    renderPage(
      <NewerAnswer first={LIMITS} next={newer}>
        {(limits) => <LimitsSection deviceId={1} person="Alex" limits={limits} />}
      </NewerAnswer>,
    );
    const game = screen.getByRole('textbox', { name: /^A Game/ });
    await userEvent.clear(game);
    await userEvent.type(game, '45');
    await userEvent.click(screen.getByRole('button', { name: 'newer answer' }));

    expect(screen.getByDisplayValue('90')).toBeInTheDocument();
    expect(game).toHaveValue('45');
    await userEvent.click(screen.getByRole('button', { name: 'Save limits' }));
    await waitFor(() => {
      expect(sent).toEqual([{ apps: [{ package: 'com.example.game', minutes: 45 }] }]);
    });
  });

  it("shows today's use and grants a request", async () => {
    const sent = capture('post', `${MANAGED}/time-requests/7`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    expect(screen.getByText('Today: 45 of 120 minutes used')).toBeInTheDocument();
    expect(screen.getByText('Alex asks for more time on the whole phone')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '30 min' }));

    await waitFor(() => {
      expect(sent).toEqual([{ grant: true, minutes: 30 }]);
    });
  });

  it('says no to a request', async () => {
    const sent = capture('post', `${MANAGED}/time-requests/7`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    await userEvent.click(screen.getByRole('button', { name: 'No' }));

    await waitFor(() => {
      expect(sent).toEqual([{ grant: false }]);
    });
  });

  it('adds time unasked', async () => {
    const sent = capture('post', `${MANAGED}/extra-time`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    await userEvent.click(screen.getByRole('button', { name: 'Add 15 min' }));

    await waitFor(() => {
      expect(sent).toEqual([{ package: null, minutes: 15 }]);
    });
  });

  it('shows and picks the whole phone in the add-time choice', async () => {
    const sent = capture('post', `${MANAGED}/extra-time`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    const choice = screen.getByRole('combobox', { name: 'For' });
    expect(choice).toHaveTextContent('the whole phone');
    await userEvent.click(choice);
    await userEvent.click(screen.getByRole('option', { name: 'A Game' }));
    expect(choice).toHaveTextContent('A Game');
    await userEvent.click(choice);
    await userEvent.click(screen.getByRole('option', { name: 'the whole phone' }));
    expect(choice).toHaveTextContent('the whole phone');
    await userEvent.click(screen.getByRole('button', { name: 'Add 15 min' }));

    await waitFor(() => {
      expect(sent).toEqual([{ package: null, minutes: 15 }]);
    });
  });

  it("sends only what changed here, so another parent's change stays", async () => {
    const sent = capture('patch', `${MANAGED}/limits`);
    // The other parent gives the game an hour, and the page reads it.
    const newer = { ...LIMITS, apps: [{ ...GAME_LIMIT, minutes: 60 }] };
    function Page() {
      const [limits, setLimits] = useState(LIMITS);
      return (
        <>
          <button
            onClick={() => {
              setLimits(newer);
            }}
          >
            Refresh
          </button>
          <LimitsSection deviceId={1} person="Alex" limits={limits} />
        </>
      );
    }
    renderPage(<Page />);
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await userEvent.clear(screen.getByRole('textbox', { name: 'Sunday' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save limits' }));

    await waitFor(() => {
      expect(sent).toEqual([
        { days: [120, 120, 120, 120, 120, 240, null].map((minutes) => ({ minutes })) },
      ]);
    });
  });

  it('takes an app off the list by sending no limit for it', async () => {
    const sent = capture('patch', `${MANAGED}/limits`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    await userEvent.click(screen.getByRole('button', { name: /A Game/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Save limits' }));

    await waitFor(() => {
      expect(sent).toEqual([{ apps: [{ package: 'com.example.game', minutes: null }] }]);
    });
  });

  it('saves the limits, an empty day meaning none', async () => {
    const sent = capture('patch', `${MANAGED}/limits`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    expect(screen.getByRole('button', { name: 'Save limits' })).toBeDisabled();
    await userEvent.clear(screen.getByRole('textbox', { name: 'Sunday' }));
    await userEvent.clear(screen.getByRole('textbox', { name: 'A Game Minutes' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'A Game Minutes' }), '45');
    await userEvent.click(screen.getByRole('button', { name: 'Save limits' }));

    await waitFor(() => {
      expect(sent).toEqual([
        {
          days: [120, 120, 120, 120, 120, 240, null].map((minutes) => ({ minutes })),
          apps: [{ package: 'com.example.game', minutes: 45 }],
        },
      ]);
    });
  });

  it('gives no limit for the rest of today', async () => {
    const sent = capture('post', `${MANAGED}/time-requests/7`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={LIMITS} />);

    // The request's choices come first, then the ones for adding time unasked.
    await userEvent.click(
      within(screen.getByRole('alert')).getByRole('button', { name: 'No limit today' }),
    );

    await waitFor(() => {
      expect(sent).toEqual([{ grant: true, minutes: 1440 }]);
    });
  });

  it('adds any number of minutes a parent types', async () => {
    const sent = capture('post', `${MANAGED}/extra-time`);
    renderPage(<LimitsSection deviceId={1} person="Alex" limits={{ ...LIMITS, requests: [] }} />);

    await userEvent.click(screen.getByRole('button', { name: 'Other amount…' }));
    const field = screen.getByRole('textbox', { name: 'Minutes to give: Add time for today' });
    await userEvent.type(field, '0');
    expect(screen.getByRole('button', { name: 'Give' })).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.type(field, '45');
    await userEvent.click(screen.getByRole('button', { name: 'Give' }));

    await waitFor(() => {
      expect(sent).toEqual([{ package: null, minutes: 45 }]);
    });
  });

  it("shows an app's extra time and today's answers", () => {
    renderPage(
      <LimitsSection
        deviceId={1}
        person="Alex"
        limits={{
          ...LIMITS,
          apps: [{ ...GAME_LIMIT, extra: 15 }],
          today: { ...LIMITS.today, extra: 1440 },
          answers: [
            {
              package: 'com.example.game',
              label: 'A Game',
              minutes: 15,
              at: '2026-11-09T20:56:00Z',
              asked: true,
              extra_id: 7,
              taken_back: true,
              on_phone: false,
            },
            {
              package: null,
              label: null,
              minutes: null,
              at: '2026-11-09T21:10:00Z',
              asked: true,
              extra_id: null,
              taken_back: false,
              on_phone: false,
            },
            {
              package: null,
              label: null,
              minutes: 1440,
              at: '2026-11-09T21:20:00Z',
              asked: false,
              extra_id: 8,
              taken_back: false,
              on_phone: false,
            },
          ],
        }}
      />,
    );

    expect(screen.getByText('12 used today, +15 extra')).toBeInTheDocument();
    expect(screen.getByText('No limit for the rest of today')).toBeInTheDocument();
    const answers = screen.getByRole('list', { name: "Today's answers" });
    expect(answers).toHaveTextContent(/A Game: \+15 min at .* \(taken back\)/);
    expect(answers).toHaveTextContent(/Whole phone: No at/);
    expect(answers).toHaveTextContent(
      /Whole phone: no limit for the rest of today at .*, added without asking/,
    );
  });

  it('takes back time after asking, and offers nothing for a no or time already taken back (internal #483)', async () => {
    const calls: string[] = [];
    server.use(
      http.delete('/api/v1/devices/1/managed/extra-time/:id', ({ params }) => {
        calls.push(String(params.id));
        return HttpResponse.json({
          notice: { code: 'limits.unlimited_ended', text: 'Ended.', params: {}, level: 'success' },
        });
      }),
    );
    renderPage(
      <LimitsSection
        deviceId={1}
        person="Alex"
        limits={{
          ...LIMITS,
          answers: [
            {
              package: 'com.example.game',
              label: 'A Game',
              minutes: 15,
              at: '2026-11-09T20:56:00Z',
              asked: true,
              extra_id: 7,
              taken_back: true,
              on_phone: false,
            },
            {
              package: null,
              label: null,
              minutes: null,
              at: '2026-11-09T21:10:00Z',
              asked: true,
              extra_id: null,
              taken_back: false,
              on_phone: false,
            },
            {
              package: null,
              label: null,
              minutes: 1440,
              at: '2026-11-09T21:20:00Z',
              asked: false,
              extra_id: 8,
              taken_back: false,
              on_phone: false,
            },
          ],
        }}
      />,
    );

    const answers = screen.getByRole('list', { name: "Today's answers" });
    expect(within(answers).queryByRole('button', { name: /Take back/ })).toBeNull();
    await userEvent.click(
      within(answers).getByRole('button', { name: /^End no limit: Whole phone/ }),
    );
    const dialog = await screen.findByRole('dialog', { name: 'End no limit today?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'End no limit' }));

    await waitFor(() => {
      expect(calls).toEqual(['8']);
    });
  });

  it('says when time was added on the phone itself', () => {
    renderPage(
      <LimitsSection
        deviceId={1}
        person="Alex"
        limits={{
          ...LIMITS,
          answers: [
            {
              package: null,
              label: null,
              minutes: 30,
              at: '2026-11-09T21:20:00Z',
              asked: false,
              extra_id: 9,
              taken_back: false,
              on_phone: true,
            },
          ],
        }}
      />,
    );

    expect(screen.getByRole('list', { name: "Today's answers" })).toHaveTextContent(
      /Whole phone: \+30 min at .*, added on the phone with the parent code/,
    );
  });

  it('warns when usage access is off', () => {
    renderPage(
      <LimitsSection deviceId={1} person="Alex" limits={{ ...LIMITS, usage_access: false }} />,
    );

    expect(screen.getByText(/Usage access is off on this phone/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'How to fix it' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home/phone-setup#fix',
    );
  });
});
