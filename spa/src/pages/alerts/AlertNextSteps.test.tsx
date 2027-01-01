import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { SafetyFindingDetail } from '@/api/endpoints/awayFromHome';
import { renderPage } from '@/test/renderWithProviders';

import { AlertNextSteps } from './AlertNextSteps';

const show = (over: Partial<SafetyFindingDetail>) =>
  renderPage(
    <AlertNextSteps
      name="Ava"
      alert={{
        id: 8,
        kind: 'other_flag',
        category: 'bullying',
        confidence: 'possible',
        found_at: '2026-12-20T14:00:00Z',
        received_at: '2026-12-20T14:00:02Z',
        state: 'new',
        false_alarm: false,
        opened: true,
        record: {},
        photo: null,
        ...over,
      }}
    />,
  );

const steps = () => screen.queryAllByRole('listitem').map((step) => step.textContent);

describe('AlertNextSteps', () => {
  it('gives the steps for the type, with the name of the child', () => {
    show({ category: 'grooming' });

    expect(screen.getByRole('heading', { name: 'What you could do' })).toBeInTheDocument();
    expect(steps()).toEqual([
      "Stay calm and tell Ava they're not in trouble.",
      'Ask who this person is and how they met.',
      "Don't reply to the person or delete the texts.",
      "If it's an adult or a stranger, report it at report.cybertip.org or call 1-800-843-5678.",
    ]);
  });

  it('says what to do when the child is the one sending', () => {
    show({ category: 'bullying' });

    expect(steps().at(-1)).toBe(
      'If Ava is the one sending them: Ask what happened before you decide on a consequence.',
    );
  });

  it('gives the grooming steps too where the sexual-talk ones refer to them', () => {
    show({ category: 'sexual_talk' });

    expect(screen.getByRole('heading', { name: 'The grooming steps' })).toBeInTheDocument();
    expect(steps()).toHaveLength(6);
  });

  it.each([
    { category: 'self_harm' },
    { record: { categories: ['bullying', 'self_harm'] } },
    { heard: ['self_harm'] },
  ])("gives self-harm's own steps whenever it is among what was flagged: %j", (over) => {
    show(over);

    expect(screen.getByText('Possible self-harm: next steps')).toBeInTheDocument();
    expect(screen.getByText(/call or text 988/)).toBeInTheDocument();
    expect(screen.getByText(/Ask Ava directly/)).toBeInTheDocument();
  });

  it('gives those for a possible sexual picture', () => {
    show({ kind: 'sexual_path', category: 'nudity' });

    expect(screen.getByText(/Don't screenshot, forward, save/)).toBeInTheDocument();
    expect(screen.queryByText('What you could do')).toBeNull();
  });

  it('says one deletion is usually nothing', () => {
    show({ kind: 'deleted_unscanned', category: null });

    expect(steps()).toEqual(['One is usually nothing. Several in a row may be worth a calm talk.']);
  });

  it('gives none where there is nothing to act on', () => {
    show({ kind: 'queue_expired', category: null });

    expect(steps()).toEqual([]);
  });
});
