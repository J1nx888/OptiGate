import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { KindleSetupHelpPage } from './KindleSetupHelpPage';
import text from './text.json';

/** Every string under setup_help, as the page must show it. */
function words(node: unknown): string[] {
  return typeof node === 'string' ? [node] : Object.values(node as object).flatMap(words);
}

describe('KindleSetupHelpPage', () => {
  it('shows every step and note in real words', () => {
    renderPage(<KindleSetupHelpPage />);
    const page = document.body.textContent;
    for (const line of words(text.setup_help)) expect(page).toContain(line);
    for (const card of [
      'How to set up Amazon Kindle',
      'Step 1: turn it on',
      'Step 2: approve a book',
      "Step 3: on the child's device",
      'Good to know',
    ]) {
      expect(screen.getByRole('heading', { name: card })).toBeInTheDocument();
    }
  });

  it('links back to the Amazon Kindle page', () => {
    renderPage(<KindleSetupHelpPage />);
    expect(screen.getByRole('link', { name: '← Back to Amazon Kindle' })).toHaveAttribute(
      'href',
      '/integrations/kindle',
    );
  });

  it.each([
    ['Open your Kindle library', 'https://read.amazon.com/kindle-library'],
    ["Open Amazon's Kindle books", 'https://www.amazon.com/kindle-dbs/storefront'],
  ])('opens Amazon in a new tab without handing over the opener: %s', (name, href) => {
    renderPage(<KindleSetupHelpPage />);
    const link = screen.getByRole('link', { name });
    expect(link).toHaveAttribute('href', href);
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
