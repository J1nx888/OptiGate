import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { YouTubeKeyHelpPage } from './YouTubeKeyHelpPage';

describe('YouTubeKeyHelpPage', () => {
  it('walks through the five steps and links back to the YouTube page', () => {
    renderPage(<YouTubeKeyHelpPage />);
    expect(
      screen.getByRole('heading', { name: 'How to get the Google key for YouTube' }),
    ).toBeInTheDocument();
    for (const step of [
      'Step 1: create a project',
      'Step 2: turn on the YouTube Data API',
      'Step 3: create the key',
      'Step 4: restrict the key',
      'Step 5: give the key to OptiGate',
    ]) {
      expect(screen.getByRole('heading', { name: step })).toBeInTheDocument();
    }
    expect(screen.getByText(/Playing a video never uses the key/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '← Back to YouTube' })).toHaveAttribute(
      'href',
      '/integrations/youtube',
    );
  });

  it('opens Google in a new tab without handing over the opener', () => {
    renderPage(<YouTubeKeyHelpPage />);
    const link = screen.getByRole('link', { name: 'Open the Credentials page' });
    expect(link).toHaveAttribute('href', 'https://console.cloud.google.com/apis/credentials');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
