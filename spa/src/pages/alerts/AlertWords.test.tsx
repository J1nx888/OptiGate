import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { AlertWords } from './AlertWords';

const WORDS = 'a line before\n<b>you</b> should not be here\na line after';

const renderWords = (record: Parameters<typeof AlertWords>[0]['record']) =>
  renderPage(<AlertWords record={record} />);

describe('AlertWords', () => {
  it('shows every line as text, the flagged ones marked', () => {
    renderWords({ words: WORDS, flagged_lines: ['<b>you</b> should not be here'] });

    const marked = screen.getByText('<b>you</b> should not be here');
    expect(marked.tagName).toBe('MARK');
    expect(screen.getByText('a line before').tagName).toBe('DIV');
    expect(screen.getByText('a line after').tagName).toBe('DIV');
  });

  it('shows nothing for an alert without words', () => {
    renderWords({ name: 'IMG_1.jpg' });

    expect(screen.queryByText(/Words the phone read/)).not.toBeInTheDocument();
  });
});
