import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { YouTubeView } from '@/api/endpoints/youtube';
import type { CuratedText } from '@/pages/integrations/curated/text';
import { CategoryScopeCard } from '@/pages/integrations/curated/CategoryScopeCard';
import { LimitsForm } from '@/pages/integrations/youtube/LimitsForm';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { AccessForm } from './AccessForm';
import { PeopleRow } from './PeopleRow';

const NOBODY = { is_global: false, user_ids: [], group_ids: [], device_ids: [] };
const AVA = { id: 1, display_name: 'Ava' };
const BEN = { id: 2, display_name: 'Ben' };
const text: CuratedText = (key) => key;

const newerAnswer = () => userEvent.click(screen.getByRole('button', { name: 'newer answer' }));

describe('settings changed elsewhere meanwhile show in an open form', () => {
  it('who a thing is for', async () => {
    renderPage(
      <NewerAnswer first={NOBODY} next={{ ...NOBODY, is_global: true }}>
        {(access) => <AccessForm access={access} busy={false} onSave={() => undefined} />}
      </NewerAnswer>,
    );
    await newerAnswer();
    expect(screen.getByRole('checkbox', { name: 'Everyone' })).toBeChecked();
  });

  it('which children a thing is for', async () => {
    renderPage(
      <NewerAnswer first={[AVA]} next={[BEN]}>
        {(approvedFor) => (
          <PeopleRow
            title="A book"
            people={[AVA, BEN]}
            approvedFor={approvedFor}
            busy={false}
            onSave={() => undefined}
          />
        )}
      </NewerAnswer>,
    );
    await userEvent.click(screen.getByRole('button', { name: /^Change/ }));
    await newerAnswer();
    expect(screen.getByRole('checkbox', { name: 'Ava' })).not.toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Ben' })).toBeChecked();
  });

  it('which categories block the service', async () => {
    const social = { id: 15, name: 'Social Media', blocks: true };
    renderPage(
      <NewerAnswer first={[social]} next={[{ ...social, blocks: false }]}>
        {(categories) => (
          <CategoryScopeCard
            categories={categories}
            people={[]}
            text={text}
            saveCategories={() => Promise.reject(new Error('not saved here'))}
            invalidate={[]}
          />
        )}
      </NewerAnswer>,
    );
    await newerAnswer();
    expect(screen.getByRole('checkbox', { name: 'Social Media' })).not.toBeChecked();
  });

  it('the limits of the video service', async () => {
    const range = { min: 1, max: 1_000_000 };
    const view = {
      api_key_set: true,
      settings: {
        quota_daily_limit: 10_000,
        search_quota_daily: 100,
        sync_interval_hours: 3,
        search_retention_days: 5,
        channel_video_limit: 5000,
      },
      setting_limits: {
        quota_daily_limit: range,
        search_quota_daily: range,
        sync_interval_hours: range,
        search_retention_days: range,
        channel_video_limit: range,
      },
      sync: { last_sync_at: null, last_error: null },
    } as unknown as YouTubeView;
    const newer = { ...view, settings: { ...view.settings, sync_interval_hours: 6 } };
    renderPage(
      <NewerAnswer first={view} next={newer}>
        {(answer) => <LimitsForm view={answer} />}
      </NewerAnswer>,
    );
    await newerAnswer();
    expect(screen.getByDisplayValue('6')).toBeInTheDocument();
  });
});
