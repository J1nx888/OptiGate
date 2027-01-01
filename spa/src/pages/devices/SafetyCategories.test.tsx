import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyCategory } from '@/api/endpoints/awayFromHome';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneSafetySection } from './PhoneSafety';
import { SafetyCategories } from './SafetyCategories';

const CATEGORIES: SafetyCategory[] = [
  { category: 'self_harm', handling: 'push' },
  { category: 'nudity', handling: 'push' },
  { category: 'drugs', handling: 'list' },
];

const renderCategories = ({ readsWords = true, remote = false } = {}) =>
  renderPage(
    <SafetyCategories
      deviceId={1}
      categories={CATEGORIES}
      readsWords={readsWords}
      remote={remote}
    />,
  );

const choicesOf = async (label: string) => {
  await userEvent.click(screen.getByRole('combobox', { name: label }));
  return within(await screen.findByRole('listbox'))
    .getAllByRole('option')
    .map((option) => option.textContent);
};

describe('SafetyCategories', () => {
  it('shows each choice', () => {
    renderCategories();

    expect(screen.getByRole('combobox', { name: 'Self-harm' })).toHaveTextContent('Push');
    expect(screen.getByRole('combobox', { name: 'Drugs' })).toHaveTextContent('List only');
  });

  it('sends a choice', async () => {
    const sent: unknown[] = [];
    server.use(
      http.put('/api/v1/devices/1/managed/safety/categories', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: {
            code: 'managed.safety.category_set',
            text: 'Saved.',
            params: {},
            level: 'success',
          },
        });
      }),
    );
    renderCategories();

    expect(await choicesOf('Drugs')).toEqual(['Push', 'List only', 'Off']);
    await userEvent.click(screen.getByRole('option', { name: 'Off' }));

    await waitFor(() => {
      expect(sent).toEqual([{ category: 'drugs', handling: 'off' }]);
    });
  });

  it("doesn't offer off for sexual pictures", async () => {
    renderCategories();

    expect(await choicesOf('Sexual pictures')).toEqual(['Push', 'List only']);
  });

  it("shows only pictures' categories for a phone that doesn't read words", () => {
    renderCategories({ readsWords: false });

    expect(screen.queryByRole('combobox', { name: 'Self-harm' })).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Drugs' })).toBeInTheDocument();
  });

  it("can't be changed from away", () => {
    renderCategories({ remote: true });

    expect(screen.getByRole('combobox', { name: 'Drugs' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
  });
});

describe('PhoneSafetySection', () => {
  const renderSection = (scanning: boolean, models: string[], categories = CATEGORIES) =>
    renderPage(
      <PhoneSafetySection
        deviceId={1}
        name="Alex's phone"
        scanning={scanning}
        categories={categories}
        report={{
          state: 'scanning',
          reasons: [],
          found: null,
          models: models.map((model) => ({
            model,
            state: 'ready',
            reason: null,
            received: null,
            size: null,
          })),
        }}
        remote={false}
      />,
    );

  it('shows the words categories once the phone reads words', () => {
    renderSection(true, ['siglip', 'ocr']);

    expect(screen.getByRole('combobox', { name: 'Self-harm' })).toBeInTheDocument();
  });

  it('offers no choice about what nothing checks for', () => {
    renderSection(true, ['siglip', 'ocr'], [{ category: 'grooming', handling: 'push' }]);

    expect(screen.queryByRole('combobox', { name: 'Grooming' })).not.toBeInTheDocument();
  });

  it('hides them before that', () => {
    renderSection(true, ['siglip']);

    expect(screen.queryByRole('combobox', { name: 'Self-harm' })).not.toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Drugs' })).toBeInTheDocument();
  });

  it('shows none while scanning is off, or from a box before them', () => {
    renderSection(false, ['siglip']);
    renderSection(true, ['siglip'], []);

    expect(screen.queryByText('Which alerts reach you')).not.toBeInTheDocument();
  });
});
