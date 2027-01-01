import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { SafetyFinding, SafetyPhoto } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { listed, openOnly, serveAlerts } from './alertFixtures';
import { AlertsPage } from './AlertsPage';

const PHOTO_URL = '/api/v1/devices/1/managed/safety/alerts/8/photo';
const KEPT_UNTIL = '2026-12-12T14:00:02Z';
const STORED: SafetyPhoto = {
  state: 'stored',
  rotation: 6,
  video: false,
  kept_until: KEPT_UNTIL,
  transcript: null,
};

const RECORD = { name: 'IMG_1.jpg', folder: 'DCIM/Camera/' };

const close = vi.fn();

const openAlert = async (photo: SafetyPhoto | null = STORED, over: Partial<SafetyFinding> = {}) => {
  const here = photo !== null && photo.state !== 'deleted';
  const asked = serveAlerts([listed({ has_photo: here, ...over })], {
    8: { photo, record: RECORD },
  });
  server.use(
    http.post(PHOTO_URL, () => {
      asked.push('view');
      return HttpResponse.arrayBuffer(new ArrayBuffer(8));
    }),
  );
  renderPage(<AlertsPage />);
  const opened = await openOnly();
  asked.length = 0;
  return { opened, asked };
};

describe('AlertPhoto', () => {
  beforeEach(() => {
    close.mockClear();
    vi.stubGlobal(
      'createImageBitmap',
      vi.fn(() => Promise.resolve({ width: 400, height: 300, close })),
    );
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
  });

  it('asks for nothing until a parent clicks, then draws it turned', async () => {
    const { opened, asked } = await openAlert();

    expect(asked).toEqual([]);
    expect(opened.querySelector('img, video, canvas')).toBeNull();

    await userEvent.click(within(opened).getByRole('button', { name: 'Show the picture' }));
    const picture = await within(opened).findByRole('img', { name: 'The picture from this alert' });

    expect(asked).toEqual(['view']);
    expect(picture).toHaveAttribute('width', '300');
    expect(picture).toHaveAttribute('height', '400');
  });

  it('lets the picture go when the alert is closed, and asks again next time', async () => {
    const { opened, asked } = await openAlert();
    await userEvent.click(within(opened).getByRole('button', { name: 'Show the picture' }));
    await within(opened).findByRole('img');

    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => {
      expect(close).toHaveBeenCalledOnce();
    });

    const again = await openOnly();
    expect(again.querySelector('canvas')).toBeNull();
    await userEvent.click(within(again).getByRole('button', { name: 'Show the picture' }));
    await within(again).findByRole('img');
    expect(asked).toEqual(['view', 'open 8', 'view']);
  });

  it('deletes only once confirmed, and then it no longer waits', async () => {
    const { opened, asked } = await openAlert();
    const deleteButton = { name: 'Reviewed, delete now' };

    await userEvent.click(within(opened).getByRole('button', deleteButton));
    const question = await screen.findByRole('dialog', { name: 'Delete this picture?' });
    await userEvent.click(within(question).getByRole('button', { name: 'Cancel' }));
    expect(asked).toEqual([]);

    await userEvent.click(await within(opened).findByRole('button', deleteButton));
    const again = await screen.findByRole('dialog', { name: 'Delete this picture?' });
    await userEvent.click(within(again).getByRole('button', deleteButton));

    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual(['delete photo 8']);
    expect(
      await screen.findByText("The photo is deleted. The alert's text stays."),
    ).toBeInTheDocument();
  });

  const STILL_HERE = { name: 'The picture is still on this box' };

  it('says until when it stays, and that a mark does not delete it', async () => {
    const { opened } = await openAlert();

    expect(within(opened).getByText(/until 12.12.2026, .* at the latest/)).toBeInTheDocument();
    expect(within(opened).getByText(/Marking the alert doesn't delete it/)).toBeInTheDocument();
  });

  it.each([
    ['We talked about it', 'mark 8 talked'],
    ['Reviewed', 'mark 8 reviewed'],
    ['False alarm', 'mark 8 dismissed false alarm'],
  ])('asks about the picture after %s, and deletes it on a yes', async (button, mark) => {
    const { opened, asked } = await openAlert();

    await userEvent.click(within(opened).getByRole('button', { name: button }));
    const question = await screen.findByRole('dialog', STILL_HERE);
    expect(within(question).getByText(/stays until 12.12.2026, /)).toBeInTheDocument();
    expect(asked).toEqual([mark]);

    await userEvent.click(within(question).getByRole('button', { name: 'Delete it now' }));
    // Marked and without its picture, it no longer waits.
    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual([mark, 'delete photo 8']);
  });

  it('keeps the picture and the mark when a parent keeps it, and says why it still waits', async () => {
    const { opened, asked } = await openAlert();

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
    const question = await screen.findByRole('dialog', STILL_HERE);
    await userEvent.click(within(question).getByRole('button', { name: 'Keep it' }));

    expect(
      await within(opened).findByRole('button', { name: 'Show the picture' }),
    ).toBeInTheDocument();
    expect(within(opened).getByRole('button', { name: 'Reviewed' })).toBeDisabled();
    expect(screen.getByText('Picture or video still on this box')).toBeInTheDocument();
    expect(asked).toEqual(['mark 8 reviewed']);
  });

  it('says when the picture could not be deleted after a mark', async () => {
    const { opened } = await openAlert();
    server.use(http.delete(PHOTO_URL, () => HttpResponse.json({}, { status: 503 })));

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
    const question = await screen.findByRole('dialog', STILL_HERE);
    await userEvent.click(within(question).getByRole('button', { name: 'Delete it now' }));

    expect(
      await within(opened).findByText("The picture couldn't be deleted. Try again."),
    ).toBeInTheDocument();
  });

  it('asks nothing when the mark was not saved, and says so', async () => {
    const { opened } = await openAlert();
    server.use(
      http.put('/api/v1/safety-alerts/marks', () =>
        HttpResponse.json(
          { error: { code: 'managed.safety.no_such_alert', text: '', params: {} } },
          { status: 404 },
        ),
      ),
    );

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));

    expect(await screen.findByText("That safety alert isn't here any more.")).toBeInTheDocument();
    expect(screen.queryByRole('dialog', STILL_HERE)).toBeNull();
  });

  it.each([null, { ...STORED, state: 'receiving' }, { ...STORED, state: 'deleted' }] as const)(
    'asks nothing after a mark when there is no picture here: %j',
    async (photo) => {
      const { opened, asked } = await openAlert(photo);

      await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed' }));
      await waitFor(() => {
        expect(asked).toEqual(['mark 8 reviewed']);
      });

      expect(screen.queryByRole('dialog', STILL_HERE)).toBeNull();
    },
  );

  it('says when it could not be shown or deleted', async () => {
    const { opened } = await openAlert();
    server.use(
      http.post(PHOTO_URL, () => HttpResponse.json({}, { status: 503 })),
      http.delete(PHOTO_URL, () => HttpResponse.json({}, { status: 503 })),
    );
    await userEvent.click(within(opened).getByRole('button', { name: 'Show the picture' }));
    expect(await within(opened).findByText("The picture couldn't be shown.")).toBeInTheDocument();
    expect(opened.querySelector('canvas')).toBeNull();

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed, delete now' }));
    const question = await screen.findByRole('dialog', { name: 'Delete this picture?' });
    await userEvent.click(within(question).getByRole('button', { name: 'Reviewed, delete now' }));
    expect(
      await within(opened).findByText("The picture couldn't be deleted. Try again."),
    ).toBeInTheDocument();
  });

  it.each([
    [null, /This box has no picture for this alert/],
    [{ ...STORED, state: 'receiving' }, 'The picture is still on its way from the phone.'],
    [{ ...STORED, state: 'deleted' }, 'The picture was deleted from this box.'],
  ] as const)('offers no picture for %j', async (photo, text) => {
    const { opened } = await openAlert(photo);

    expect(within(opened).getByText(text)).toBeInTheDocument();
    expect(within(opened).queryByRole('button', { name: 'Show the picture' })).toBeNull();
    expect(within(opened).queryByRole('button', { name: 'Reviewed, delete now' })).toBeNull();
  });

  it.each(['sexual_path', 'deleted_unscanned', 'queue_expired', 'degraded'] as const)(
    'never offers one for %s, whatever the box says',
    async (kind) => {
      const { opened } = await openAlert(STORED, {
        kind,
        category: kind === 'sexual_path' ? 'nudity' : null,
      });

      expect(within(opened).queryByRole('button', { name: 'Show the picture' })).toBeNull();
      expect(opened.querySelector('img, video, canvas')).toBeNull();
    },
  );
});
