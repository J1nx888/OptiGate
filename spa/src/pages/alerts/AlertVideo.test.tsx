import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { SafetyPhoto } from '@/api/endpoints/awayFromHome';
import { renderPage } from '@/test/renderWithProviders';

import { listed, openOnly, serveAlerts } from './alertFixtures';
import { AlertsPage } from './AlertsPage';

const VIDEO_URL = '/api/v1/devices/1/managed/safety/alerts/8/video';
const KEPT_UNTIL = '2026-12-12T14:00:02Z';
const STORED: SafetyPhoto = {
  state: 'stored',
  rotation: 1,
  video: true,
  kept_until: KEPT_UNTIL,
  transcript: 'none',
};

const RECORD = {
  name: 'VID_1.mp4',
  folder: 'DCIM/Camera/',
  video: true,
  duration_ms: 125_000,
  frames_checked: 140,
  flagged_at_ms: [12_400, 65_000],
} as const;

const openAlert = async (video: SafetyPhoto | null = STORED) => {
  const here = video !== null && video.state !== 'deleted';
  const asked = serveAlerts([listed({ found_in: 'video', has_photo: here })], {
    8: { photo: video, record: { ...RECORD, flagged_at_ms: [...RECORD.flagged_at_ms] } },
  });
  renderPage(<AlertsPage />);
  const opened = await openOnly();
  asked.length = 0;
  return { opened, asked };
};

const playerIn = (opened: HTMLElement) => opened.querySelector('video');

describe('AlertVideo', () => {
  it('asks for nothing until a parent chooses to watch, then plays from the box', async () => {
    const { opened } = await openAlert();

    expect(playerIn(opened)).toBeNull();

    await userEvent.click(within(opened).getByRole('button', { name: 'Watch the video' }));

    expect(playerIn(opened)).toHaveAttribute('src', VIDEO_URL);
    expect(within(opened).queryByRole('button', { name: 'Watch the video' })).toBeNull();
  });

  it('jumps to a flagged moment, starting the player there if it was not open', async () => {
    const { opened } = await openAlert();

    await userEvent.click(within(opened).getByRole('button', { name: '1:05' }));
    const player = playerIn(opened);
    if (!player) throw new Error('no player');
    fireEvent.loadedMetadata(player);

    expect(player.currentTime).toBe(65);

    await userEvent.click(within(opened).getByRole('button', { name: '0:12' }));
    expect(player.currentTime).toBe(12.4);
  });

  it('gives its length, the frames checked and the flagged times', async () => {
    const { opened } = await openAlert();

    expect(within(opened).getByText('2:05')).toBeInTheDocument();
    expect(within(opened).getByText('140')).toBeInTheDocument();
    expect(within(opened).getByText('0:12, 1:05')).toBeInTheDocument();
  });

  it('says so when this browser cannot play it', async () => {
    const { opened } = await openAlert();
    await userEvent.click(within(opened).getByRole('button', { name: 'Watch the video' }));

    const player = playerIn(opened);
    if (!player) throw new Error('no player');
    fireEvent.error(player);

    expect(await within(opened).findByText(/couldn't be played here/)).toBeInTheDocument();
  });

  it('asks before deleting, naming the video and its transcript', async () => {
    const { opened, asked } = await openAlert();

    await userEvent.click(within(opened).getByRole('button', { name: 'Reviewed, delete now' }));
    const question = await screen.findByRole('dialog', { name: 'Delete this video?' });
    expect(within(question).getByText(/its transcript/)).toBeInTheDocument();
    await userEvent.click(within(question).getByRole('button', { name: 'Reviewed, delete now' }));

    expect(await screen.findByText('No alerts are waiting for you.')).toBeInTheDocument();
    expect(asked).toEqual(['delete photo 8']);
  });

  it.each([
    [null, 'This box has no video for this alert.'],
    [{ ...STORED, state: 'receiving' } as const, 'The video is still on its way from the phone.'],
    [{ ...STORED, state: 'deleted' } as const, 'The video was deleted from this box.'],
  ])('says why there is nothing to watch: %o', async (video, text) => {
    const { opened } = await openAlert(video);

    expect(within(opened).getByText(new RegExp(text.replace('.', '\\.')))).toBeInTheDocument();
    expect(within(opened).queryByRole('button', { name: 'Watch the video' })).toBeNull();
  });
});
