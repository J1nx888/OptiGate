import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { TwitchSetupHelpPage } from './TwitchSetupHelpPage';

describe('TwitchSetupHelpPage', () => {
  it('walks through the three steps and links back to the Twitch page', () => {
    renderPage(<TwitchSetupHelpPage />);
    expect(
      screen.getByRole('heading', { name: 'How to get a Twitch Client ID and secret' }),
    ).toBeInTheDocument();
    for (const step of [
      'Before you start',
      'Step 1: register the application',
      'Step 2: copy the Client ID and create a secret',
      'Step 3: give them to OptiGate',
      'If Twitch rejects them',
      'Know before you turn it on',
    ]) {
      expect(screen.getByRole('heading', { name: step })).toBeInTheDocument();
    }
    expect(screen.getByText(/Playing a stream never uses them/)).toBeInTheDocument();
    expect(screen.getByText(/draw chat into the video picture itself/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '← Back to Twitch' })).toHaveAttribute(
      'href',
      '/integrations/twitch',
    );
  });

  it('opens Twitch in a new tab without handing over the opener', () => {
    renderPage(<TwitchSetupHelpPage />);
    const link = screen.getByRole('link', { name: 'Open the developer console' });
    expect(link).toHaveAttribute('href', 'https://dev.twitch.tv/console');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
