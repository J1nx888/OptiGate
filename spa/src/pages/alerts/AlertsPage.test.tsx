import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { listed, openOnly, serveAlerts, textAlert } from './alertFixtures';
import { AlertsPage } from './AlertsPage';

const show = (at = '/alerts') => renderPage(<AlertsPage />, { path: at, pattern: '/alerts' });

const PHOTO = {
  state: 'stored',
  rotation: 1,
  video: false,
  kept_until: '2027-01-03T14:00:02Z',
  transcript: null,
} as const;

const three = () => [
  textAlert({ id: 1, found_at: '2026-12-18T14:00:00Z' }),
  textAlert({ id: 2, found_at: '2026-12-19T14:00:00Z' }),
  textAlert({ id: 3, found_at: '2026-12-20T14:00:00Z' }),
];

const titles = async () =>
  (await screen.findAllByRole('heading', { level: 2 })).map((title) => title.textContent);

const choose = async (filter: string, option: string | RegExp) => {
  await userEvent.click(await screen.findByRole('combobox', { name: filter }));
  await userEvent.click(await screen.findByRole('option', { name: option }));
};

describe('AlertsPage: the list', () => {
  it("lists every child's, self-harm first, and says only what kind each is", async () => {
    const asked = serveAlerts([
      listed({ id: 1, user_id: 6, person: 'Ben', device: "Ben's phone" }),
      ...three().map((alert) => ({ ...alert, id: alert.id + 10 })),
      listed({ id: 2, category: 'self_harm', found_in: 'search' }),
      listed({ id: 3, kind: 'deleted_unscanned', category: null, found_in: null }),
      listed({ id: 4, category: 'grooming', found_in: 'text', party: 'Sam' }),
    ]);
    show();

    expect(await titles()).toEqual([
      'Possible self-harm, in a search',
      'Possible weapons, in a picture',
      'Possible bullying, 3 alerts with Riley',
      'An item was deleted before it could be checked',
      'Possible grooming, in a text with Sam',
    ]);
    expect(screen.getByText('Look at this first')).toBeInTheDocument();
    expect(screen.getByText(/\. Usually nothing\.$/)).toBeInTheDocument();
    expect(asked).toEqual([]);
  });

  it('names the child unless the name of the phone does', async () => {
    serveAlerts([listed({ id: 1 }), listed({ id: 2, category: 'drugs', device: 'Old phone' })]);
    show();

    expect(await screen.findByText(/^Ava's phone, /)).toBeInTheDocument();
    expect(screen.getByText(/^Ava, Old phone, /)).toBeInTheDocument();
  });

  it('filters by child, and by what a parent handled', async () => {
    serveAlerts([
      listed({ id: 1 }),
      listed({ id: 2, user_id: 6, person: 'Ben', category: 'drugs' }),
      listed({ id: 3, user_id: 6, person: 'Ben', category: 'violence', state: 'talked' }),
    ]);
    show();

    await choose('Child', 'Ben');
    expect(await titles()).toEqual(['Possible drugs, in a picture']);
    expect(screen.getByText('Waiting for you (1)')).toBeInTheDocument();

    await choose('Alerts', 'Handled');
    expect(await titles()).toEqual(['Possible violence or threats, in a picture']);
    expect(screen.getByText('Talked about it')).toBeInTheDocument();

    await choose('Child', 'Ava');
    expect(await screen.findByText('No handled alerts in the last 14 days.')).toBeInTheDocument();
  });

  it("opens at a child's own from a link", async () => {
    serveAlerts([listed({ id: 1 }), listed({ id: 2, user_id: 6, person: 'Ben' })]);
    show('/alerts?child=6');

    expect(await titles()).toHaveLength(1);
    expect(screen.getByRole('combobox', { name: 'Child' })).toHaveTextContent('Ben');
  });

  it('says when there are none', async () => {
    serveAlerts([]);
    show();

    expect(await screen.findByText('No safety alerts in the last 14 days.')).toBeInTheDocument();
  });

  it('says the alerts did not load instead of that there are none', async () => {
    serveAlerts([]);
    server.use(http.get('/api/v1/safety-alerts', () => HttpResponse.json({}, { status: 500 })));
    show();

    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});

describe('AlertsPage: opening', () => {
  it('opens the newest of a group only, and each other one when asked', async () => {
    const asked = serveAlerts(three());
    show();
    const opened = await openOnly();

    expect(asked).toEqual(['open 3']);
    const times = within(within(opened).getByRole('group')).getAllByRole('button');
    expect(times.map((time) => time.getAttribute('aria-pressed'))).toEqual([
      'true',
      'false',
      'false',
    ]);
    const [, second] = times;
    if (!second) throw new Error('no second alert');
    await userEvent.click(second);

    await waitFor(() => {
      expect(second).toHaveAttribute('aria-pressed', 'true');
    });
    expect(asked).toEqual(['open 3', 'open 2']);

    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('region')).toBeNull();
  });

  it('says when one could not be opened', async () => {
    serveAlerts([listed()]);
    server.use(
      http.post('/api/v1/devices/1/managed/safety/alerts/8/open', () =>
        HttpResponse.json(
          { error: { code: 'managed.safety.no_such_alert', text: '', params: {} } },
          { status: 404 },
        ),
      ),
    );
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));

    expect(await screen.findByText("That safety alert isn't here any more.")).toBeInTheDocument();
    expect(screen.queryByRole('region')).toBeNull();
  });
});

describe('AlertsPage: marking', () => {
  it('marks one at once', async () => {
    const asked = serveAlerts([listed()]);
    show();
    await userEvent.click(
      within(await openOnly()).getByRole('button', { name: 'We talked about it' }),
    );

    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual(['open 8', 'mark 8 talked']);
  });

  it('asks first while some of a group were never opened, then marks all of it', async () => {
    const asked = serveAlerts(three());
    show();
    const opened = await openOnly();
    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));

    expect(
      await screen.findByText("2 of these 3 alerts haven't been opened. Mark all 3?"),
    ).toBeInTheDocument();
    expect(asked).toEqual(['open 3']);

    await userEvent.click(screen.getByRole('button', { name: 'Mark all 3' }));
    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual(['open 3', 'mark 3,2,1 reviewed']);
  });

  it('opens the next one not opened, until a mark needs no question', async () => {
    const asked = serveAlerts(three());
    show();
    const opened = await openOnly();

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Open them first' }));
    await waitFor(() => {
      expect(asked).toEqual(['open 3', 'open 2']);
    });

    await userEvent.click(await screen.findByRole('button', { name: 'Reviewed' }));
    expect(
      await screen.findByText("1 of these 3 alerts hasn't been opened. Mark all 3?"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Open it first' }));
    await waitFor(() => {
      expect(asked.at(-1)).toBe('open 1');
    });

    await userEvent.click(await screen.findByRole('button', { name: 'Reviewed' }));
    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked.at(-1)).toBe('mark 3,2,1 reviewed');
  });

  it('asks once for all the pictures of a group', async () => {
    const pictures = [1, 2, 3].map((id) => listed({ id, has_photo: true, opened: true }));
    const asked = serveAlerts(pictures, { 1: { photo: PHOTO } });
    show();
    const opened = await openOnly();
    asked.length = 0;
    await userEvent.click(within(opened).getByRole('button', { name: 'False alarm' }));

    const question = await screen.findByRole('dialog', {
      name: '3 pictures are still on this box',
    });
    await userEvent.click(within(question).getByRole('button', { name: 'Delete them now' }));

    await waitFor(() => {
      expect(asked).toEqual([
        'mark 1,2,3 dismissed false alarm',
        'delete photo 1',
        'delete photo 2',
        'delete photo 3',
      ]);
    });
  });
});

describe('AlertsPage: while the reload after an action is held up', () => {
  /** From now on, nothing under the menu's counts answers, the list included. */
  const holdReloads = () => {
    const held = async () => {
      await delay('infinite');
      return HttpResponse.json({});
    };
    server.use(http.get('/api/v1/meta', held), http.get('/api/v1/safety-alerts', held));
  };

  it('is ready at once, and counts what was opened here', async () => {
    const asked = serveAlerts(three());
    show();
    await screen.findByRole('button', { name: 'Open' });
    holdReloads();
    const opened = await openOnly();

    expect(screen.getByRole('button', { name: 'Close' })).toBeEnabled();
    const [, second] = within(within(opened).getByRole('group')).getAllByRole('button');
    if (!second) throw new Error('no second alert');
    await userEvent.click(second);
    await waitFor(() => {
      expect(second).toHaveAttribute('aria-pressed', 'true');
    });

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
    expect(
      await screen.findByText("1 of these 3 alerts hasn't been opened. Mark all 3?"),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Mark all 3' }));
    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual(['open 3', 'open 2', 'mark 3,2,1 reviewed']);
  });

  it('leaves the buttons of a marked one that still waits for its picture', async () => {
    serveAlerts([listed({ has_photo: true })], { 8: { photo: PHOTO } });
    show();
    await screen.findByRole('button', { name: 'Open' });
    holdReloads();
    const opened = await openOnly();
    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Keep it' }));

    expect(await within(opened).findByRole('button', { name: 'False alarm' })).toBeEnabled();
    expect(within(opened).getByRole('button', { name: 'Reviewed' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Close', expanded: true })).toBeEnabled();
  });

  it('takes deleted ones off the list', async () => {
    serveAlerts([listed({ id: 1 }), listed({ id: 2, category: 'drugs' })]);
    show();
    const [first] = await screen.findAllByRole('button', { name: 'Open' });
    if (!first) throw new Error('no alert');
    holdReloads();
    await userEvent.click(first);
    await userEvent.click(await screen.findByRole('button', { name: 'Delete this alert' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Delete it' }));

    await waitFor(() => {
      expect(screen.getAllByRole('listitem')).toHaveLength(1);
    });
    expect(screen.getByRole('button', { name: 'Open' })).toBeEnabled();
  });
});

describe('AlertsPage: deleting', () => {
  it('deletes a group once confirmed, saying how many were never opened', async () => {
    const asked = serveAlerts(three());
    show();
    const opened = await openOnly();
    await userEvent.click(within(opened).getByRole('button', { name: 'Delete all 3' }));

    const question = await screen.findByRole('dialog', { name: 'Delete these 3 alerts?' });
    expect(within(question).getByText('2 of them were never opened.')).toBeInTheDocument();
    await userEvent.click(within(question).getByRole('button', { name: 'Delete them' }));

    expect(await screen.findByText('No safety alerts in the last 14 days.')).toBeInTheDocument();
    expect(asked).toEqual(['open 3', 'delete 3', 'delete 2', 'delete 1']);
    expect(await screen.findByText('3 alert(s) deleted.')).toBeInTheDocument();
  });

  it.each([
    [{}, 'Its text is deleted', false],
    [{ has_photo: true }, 'Its text and its picture are deleted', false],
    [{ kind: 'sexual_path', category: 'nudity' }, 'Its text is deleted', true],
  ] as const)('says what goes with one alert: %j', async (over, text, report) => {
    const asked = serveAlerts([listed(over)]);
    show();
    const opened = await openOnly();
    await userEvent.click(within(opened).getByRole('button', { name: 'Delete this alert' }));

    const question = await screen.findByRole('dialog', { name: 'Delete this alert?' });
    expect(within(question).getByText(new RegExp(`^${text}`))).toBeInTheDocument();
    expect(within(question).queryAllByText(/NCMEC/)).toHaveLength(report ? 1 : 0);
    await userEvent.click(within(question).getByRole('button', { name: 'Cancel' }));
    expect(asked).toEqual(['open 8']);
  });

  it('says when not all could be deleted, and keeps those listed', async () => {
    serveAlerts(three());
    show();
    const opened = await openOnly();
    server.use(
      http.delete('/api/v1/devices/1/managed/safety/alerts/2', () =>
        HttpResponse.json({}, { status: 503 }),
      ),
    );
    await userEvent.click(within(opened).getByRole('button', { name: 'Delete all 3' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Delete them' }));

    expect(await screen.findByText(/^Not everything could be deleted/)).toBeInTheDocument();
    expect(await titles()).toEqual(['Possible bullying, 2 alerts with Riley']);
  });
});
