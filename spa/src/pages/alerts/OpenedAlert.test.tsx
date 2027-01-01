import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { SafetyFinding, SafetyFindingRecord, SafetyPhoto } from '@/api/endpoints/awayFromHome';
import { renderPage } from '@/test/renderWithProviders';

import { listed, openOnly, serveAlerts, textAlert } from './alertFixtures';
import { AlertsPage } from './AlertsPage';

const FILE: SafetyFindingRecord = {
  source: 'index',
  name: 'IMG_20261220_093012.jpg',
  folder: 'DCIM/Camera/',
  mime_type: 'image/jpeg',
  size_bytes: 204800,
  width: 4000,
  height: 3000,
};
const VIDEO: SafetyFindingRecord = {
  ...FILE,
  name: 'VID_20261220_220455.mp4',
  mime_type: 'video/mp4',
  video: true,
  duration_ms: 62_000,
};
const SEXUAL = { kind: 'sexual_path', category: 'nudity' } as const;

const open = async (
  alert: SafetyFinding,
  record: SafetyFindingRecord,
  photo: SafetyPhoto | null = null,
) => {
  serveAlerts([alert], { [alert.id]: { record, photo } });
  renderPage(<AlertsPage />);
  return openOnly();
};

const noPicture = (opened: HTMLElement) => {
  expect(opened.querySelector('img, video, canvas')).toBeNull();
};

describe('OpenedAlert', () => {
  it('shows a flagged text with who it was with and the texts around it (internal #535)', async () => {
    const opened = await open(textAlert(), {
      message: true,
      source: 'sms',
      direction: 'in',
      party: 'Riley',
      text: 'made-up text three',
      sent_ms: 1_795_800_000_000,
      categories: ['bullying'],
      flagged_by: 'words',
      before: [{ direction: 'out', text: 'made-up text one', sent_ms: 1_795_799_000_000 }],
    });

    expect(within(opened).getByText('made-up text one')).toBeInTheDocument();
    expect(within(opened).getByText('made-up text three')).toBeInTheDocument();
    expect(within(opened).getByText(/added when they arrive/)).toBeInTheDocument();
    expect(within(opened).getByText('Text message (SMS)')).toBeInTheDocument();
    noPicture(opened);
  });

  it('shows a conversation the box judged from an older phone, its last text marked, waiting for nothing after (internal #535)', async () => {
    const opened = await open(textAlert({ category: 'grooming' }), {
      message: true,
      direction: 'in',
      party: 'Riley',
      text: 'made-up text newest',
      sent_ms: 1_795_800_000_000,
      categories: ['grooming'],
      flagged_by: 'conversation',
      before: [{ direction: 'out', text: 'made-up text older', sent_ms: 1_795_799_000_000 }],
      after: [],
    });

    expect(within(opened).getByText(/which the box judged together/)).toBeInTheDocument();
    expect(within(opened).getByText('made-up text older')).toBeInTheDocument();
    expect(within(opened).getByText('made-up text newest')).toBeInTheDocument();
    expect(within(opened).queryByText(/added when they arrive/)).toBeNull();
  });

  it('shows a flagged search with its browser and the searches around it (internal #535)', async () => {
    const opened = await open(listed({ category: 'violence', found_in: 'search' }), {
      search: true,
      text: 'made-up search three',
      sent_ms: 1_795_800_000_000,
      browser: 'chrome',
      engine: 'duckduckgo',
      categories: ['violence'],
      flagged_by: 'words',
      before: [{ browser: 'google_app', text: 'made-up search one', sent_ms: 1_795_799_000_000 }],
      after: [{ browser: 'chrome', text: 'made-up search four', sent_ms: 1_795_801_000_000 }],
    });

    expect(within(opened).getByText('made-up search one')).toBeInTheDocument();
    expect(within(opened).getByText('made-up search three')).toBeInTheDocument();
    expect(within(opened).getByText('made-up search four')).toBeInTheDocument();
    expect(within(opened).getByText(/^Google app, /)).toBeInTheDocument();
    expect(within(opened).getByText('DuckDuckGo')).toBeInTheDocument();
    expect(within(opened).queryByText(/added when they are made/)).toBeNull();
    noPicture(opened);
  });

  it('opens a sexual-path alert as text, a blank placeholder and the next steps, never a picture', async () => {
    const opened = await open(listed(SEXUAL), FILE);

    expect(
      within(opened).getByText(/OptiGate did not copy this image or video/),
    ).toBeInTheDocument();
    expect(
      within(opened).getByRole('img', { name: 'No picture: it never leaves the phone' }),
    ).toBeInTheDocument();
    expect(within(opened).getByText(/Don't screenshot, forward, save/)).toBeInTheDocument();
    expect(within(opened).getByText('DCIM/Camera/')).toBeInTheDocument();
    expect(
      within(opened).getByText(
        /IMG_20261220_093012\.jpg, in DCIM\/Camera\/\. Open it there only to delete it/,
      ),
    ).toBeInTheDocument();
    expect(within(opened).queryByText(/Only one of the two nudity detectors/)).toBeNull();
    noPicture(opened);
  });

  it('says when only one nudity model flagged a video (step 4)', async () => {
    const opened = await open(listed({ ...SEXUAL, found_in: 'video' }), {
      ...VIDEO,
      one_model: true,
    });

    expect(
      within(opened).getByText(/Only one of the two nudity detectors flagged this video/),
    ).toBeInTheDocument();
    noPicture(opened);
  });

  it('shows the words of one flagged for them, and how to find it', async () => {
    const opened = await open(listed({ category: 'bullying' }), {
      ...FILE,
      words: 'one\ntwo',
      flagged_lines: ['two'],
      categories: ['bullying', 'drugs'],
      flagged_by: 'words',
    });

    expect(within(opened).getByText('two').tagName).toBe('MARK');
    expect(within(opened).getByText('bullying, drugs')).toBeInTheDocument();
    expect(within(opened).getByText(/To find it on the phone/)).toBeInTheDocument();
    expect(within(opened).queryByText(/only to delete it/)).not.toBeInTheDocument();
  });

  it("says one was found by the 60-day scan, and the file's own date (slice 3e)", async () => {
    const opened = await open(listed(SEXUAL), {
      ...FILE,
      setup: true,
      dated_ms: Date.UTC(2026, 9, 20, 12),
    });

    expect(within(opened).getByText('Found by')).toBeInTheDocument();
    expect(within(opened).getByText(/check of the last 60 days/)).toBeInTheDocument();
    expect(within(opened).getByText('Taken or added')).toBeInTheDocument();
  });

  it('shows only the flagged frame of a video too large to send, as a photo (step 4c)', async () => {
    const opened = await open(
      listed({ found_in: 'video', has_photo: true }),
      { ...VIDEO, frame_only: true },
      {
        state: 'stored',
        video: false,
        rotation: 1,
        kept_until: '2027-01-03T14:00:00Z',
        transcript: null,
      },
    );

    expect(within(opened).getByText(/sent only the frame that flagged it/)).toBeInTheDocument();
    expect(within(opened).getByRole('button', { name: 'Show the picture' })).toBeInTheDocument();
    expect(within(opened).queryByRole('button', { name: 'Watch the video' })).toBeNull();
  });

  it('says a video that changed after its check sent nothing, and offers no file (step 4c)', async () => {
    const opened = await open(listed({ found_in: 'video' }), { ...VIDEO, file_changed: true });

    expect(
      within(opened).getByText(/changed on the phone after it was checked/),
    ).toBeInTheDocument();
    expect(within(opened).queryByText(/This box has no video/)).toBeNull();
    expect(
      within(opened).queryByRole('button', { name: /Show the picture|Watch the video/ }),
    ).toBeNull();
  });

  it('says what a picture that never arrived means, and offers none', async () => {
    const opened = await open(
      listed({ kind: 'queue_expired', category: null, confidence: null, found_in: null }),
      {},
    );

    expect(screen.getByText('A flagged item never reached the box')).toBeInTheDocument();
    expect(within(opened).getByText(/tried for 3 days/)).toBeInTheDocument();
    expect(within(opened).queryByRole('button', { name: 'Show the picture' })).toBeNull();
  });
});
