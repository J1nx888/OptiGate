import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyFinding } from '@/api/endpoints/awayFromHome';
import { listed, openOnly, serveAlerts } from '@/pages/alerts/alertFixtures';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { HandledSafetyAlerts, WaitingSafetyAlerts } from './PhoneSafetyAlerts';

const CATEGORIES = ['weapons', 'drugs', 'violence', 'bullying', 'profanity'];

/** Each of another type, so that none are grouped. */
const alert = (id: number, over: Partial<SafetyFinding> = {}) =>
  listed({ id, category: CATEGORIES[id - 1] ?? null, ...over });

const render = () =>
  renderPage(
    <>
      <WaitingSafetyAlerts deviceId={1} />
      <HandledSafetyAlerts deviceId={1} />
    </>,
  );

const titles = async () =>
  (await screen.findAllByRole('heading', { level: 3 })).map((title) => title.textContent);

const CLEAR = { name: 'Clear handled alerts' };

describe("the device page's safety alerts", () => {
  it("shows this phone's new ones and any with a picture, and folds the handled ones away", async () => {
    serveAlerts([
      alert(1),
      alert(2, { state: 'dismissed', has_photo: true }),
      alert(3, { state: 'reviewed' }),
      alert(4, { state: 'talked' }),
      alert(5, { device_id: 2 }),
    ]);
    render();

    expect(await titles()).toEqual([
      'Possible weapons, in a picture',
      'Possible drugs, in a picture',
    ]);
    expect(screen.getAllByText('Picture or video still on this box')).toHaveLength(1);

    const show = screen.getByRole('button', { name: 'Show 2 handled alerts' });
    expect(show).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(show);
    expect(await titles()).toHaveLength(4);

    const hide = screen.getByRole('button', { name: 'Hide handled alerts' });
    expect(hide).toHaveAttribute('aria-expanded', 'true');
    await userEvent.click(hide);
    expect(await titles()).toHaveLength(2);
  });

  it('counts the waiting ones, and shows three until asked for all (internal #684)', async () => {
    serveAlerts([1, 2, 3, 4, 5].map((id) => alert(id)));
    render();

    expect(await screen.findByText('5 to review')).toBeInTheDocument();
    expect(await titles()).toHaveLength(3);
    await userEvent.click(screen.getByRole('button', { name: 'Show all 5' }));
    expect(await titles()).toHaveLength(5);
    await userEvent.click(screen.getByRole('button', { name: 'Show fewer' }));
    expect(await titles()).toHaveLength(3);
  });

  it('opens one where it is, as the Alerts page does', async () => {
    const asked = serveAlerts([alert(1)]);
    render();
    const opened = await openOnly();

    expect(within(opened).getByText('What you could do')).toBeInTheDocument();
    expect(asked).toEqual(['open 1']);
  });

  it('offers nothing to clear when every alert still needs a parent', async () => {
    serveAlerts([alert(1), alert(2, { state: 'dismissed', has_photo: true })]);
    render();

    expect(await titles()).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /handled/ })).toBeNull();
  });

  it('says when nothing is waiting, and when there are none at all', async () => {
    serveAlerts([alert(3, { state: 'reviewed' })]);
    const { unmount } = render();
    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show 1 handled alert' })).toBeInTheDocument();
    unmount();

    serveAlerts([]);
    render();
    expect(await screen.findByText('No safety alerts in the last 14 days.')).toBeInTheDocument();
  });

  it('says the alerts did not load instead of that there are none', async () => {
    server.use(http.get('/api/v1/safety-alerts', () => HttpResponse.json({}, { status: 500 })));
    render();

    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.queryByText('No safety alerts in the last 14 days.')).toBeNull();
  });
});

describe('clearing the handled alerts', () => {
  it('clears exactly those, only once confirmed', async () => {
    const asked = serveAlerts([
      alert(1),
      alert(2, { state: 'dismissed', has_photo: true }),
      alert(3, { state: 'reviewed' }),
      alert(4, { state: 'talked' }),
    ]);
    render();

    await userEvent.click(await screen.findByRole('button', CLEAR));
    const question = await screen.findByRole('dialog', { name: 'Delete 2 handled alerts?' });
    expect(within(question).queryByText(/NCMEC/)).toBeNull();
    await userEvent.click(within(question).getByRole('button', { name: 'Cancel' }));
    expect(asked).toEqual([]);

    await userEvent.click(await screen.findByRole('button', CLEAR));
    const again = await screen.findByRole('dialog', { name: 'Delete 2 handled alerts?' });
    await userEvent.click(within(again).getByRole('button', { name: 'Delete them' }));

    await waitFor(() => {
      expect(screen.queryByRole('button', CLEAR)).toBeNull();
    });
    expect(asked).toEqual(['clear 3,4']);
    expect(await titles()).toHaveLength(2);
  });

  it('says how many alerts of possible sexual content would go', async () => {
    const sexual = { kind: 'sexual_path', category: 'nudity' } as const;
    serveAlerts([
      alert(3, { state: 'reviewed', ...sexual }),
      alert(4, { state: 'dismissed', ...sexual }),
      alert(5, { state: 'dismissed' }),
    ]);
    render();

    await userEvent.click(await screen.findByRole('button', CLEAR));
    const question = await screen.findByRole('dialog', { name: 'Delete 3 handled alerts?' });
    expect(
      within(question).getByText(/^2 alerts of possible sexual content would go.*NCMEC/),
    ).toBeInTheDocument();
  });

  it('says when they could not be cleared, and keeps them', async () => {
    serveAlerts([alert(3, { state: 'reviewed' })]);
    server.use(
      http.post('/api/v1/devices/1/managed/safety/alerts/clear', () =>
        HttpResponse.json({}, { status: 503 }),
      ),
    );
    render();

    await userEvent.click(await screen.findByRole('button', CLEAR));
    await userEvent.click(await screen.findByRole('button', { name: 'Delete them' }));

    expect(await screen.findByText(/^Not everything could be deleted/)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Show 1 handled alert' })).toBeInTheDocument();
  });
});
