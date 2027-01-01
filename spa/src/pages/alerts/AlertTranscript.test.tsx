import { within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyPhoto, SafetyTranscript } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { listed, openOnly, serveAlerts } from './alertFixtures';
import { AlertsPage } from './AlertsPage';

const TRANSCRIPT_URL = '/api/v1/devices/1/managed/safety/alerts/8/transcript';
const KEPT_UNTIL = '2026-12-12T14:00:02Z';

const stored = (transcript: SafetyPhoto['transcript']): SafetyPhoto => ({
  state: 'stored',
  rotation: 1,
  video: true,
  kept_until: KEPT_UNTIL,
  transcript,
});

const TRANSCRIPT: SafetyTranscript = {
  state: 'done',
  segments: [
    { start_ms: 0, end_ms: 4_000, text: 'Hello there everyone', categories: [] },
    { start_ms: 65_000, end_ms: 68_000, text: 'Leave the group now', categories: ['bullying'] },
  ],
};

const RECORD = {
  name: 'VID_1.mp4',
  folder: 'DCIM/Camera/',
  video: true,
  duration_ms: 125_000,
} as const;

const openAlert = async (transcript: SafetyPhoto['transcript'], heard: string[] = []) => {
  const asked = serveAlerts([listed({ found_in: 'video', has_photo: true })], {
    8: { photo: stored(transcript), record: RECORD, heard },
  });
  server.use(
    http.get(TRANSCRIPT_URL, () => {
      asked.push('transcript');
      return HttpResponse.json(TRANSCRIPT);
    }),
  );
  renderPage(<AlertsPage />);
  const opened = await openOnly();
  asked.length = 0;
  return { opened, asked };
};

describe('AlertTranscript', () => {
  it('asks for nothing until a parent chooses to read it', async () => {
    const { opened, asked } = await openAlert('done');

    expect(asked).toEqual([]);
    await userEvent.click(within(opened).getByRole('button', { name: 'Read the transcript' }));

    expect(await within(opened).findByText('Hello there everyone')).toBeInTheDocument();
    expect(asked).toEqual(['transcript']);
  });

  it('highlights a flagged line with what for, and searches', async () => {
    const { opened } = await openAlert('done', ['bullying']);
    await userEvent.click(within(opened).getByRole('button', { name: 'Read the transcript' }));

    const flagged = await within(opened).findByText('Leave the group now');
    expect(flagged.tagName).toBe('MARK');
    expect(within(opened).getAllByText('bullying').length).toBeGreaterThan(0);
    expect(within(opened).getByText('Heard in its sound')).toBeInTheDocument();

    await userEvent.type(within(opened).getByLabelText('Search the transcript'), 'group');
    expect(within(opened).queryByText('Hello there everyone')).not.toBeInTheDocument();
    expect(within(opened).getByText('Leave the group now')).toBeInTheDocument();
  });

  it("starts the player at a line's time", async () => {
    const { opened } = await openAlert('done');
    await userEvent.click(within(opened).getByRole('button', { name: 'Read the transcript' }));

    await userEvent.click(await within(opened).findByRole('button', { name: 'Play from 1:05' }));

    expect(opened.querySelector('video')).not.toBeNull();
  });

  it.each([
    ['waiting', /made when the box is quiet/],
    ['working', /being made on this box/],
    ['none', /has no sound/],
    ['failed', /couldn't be made/],
  ] as const)('says where a %s transcript is, and offers none', async (state, text) => {
    const { opened } = await openAlert(state);

    expect(within(opened).getByText(text)).toBeInTheDocument();
    expect(within(opened).queryByRole('button', { name: 'Read the transcript' })).toBeNull();
  });
});
