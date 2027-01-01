import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { DiscordSetupHelpPage } from './DiscordSetupHelpPage';

const REDIRECT = 'https://optigate.home/kids/api/v1/discord/connected';

function serve() {
  server.use(
    http.get('/api/v1/integrations/discord', () =>
      HttpResponse.json({
        enabled: true,
        credentials_set: false,
        bot_token_set: false,
        redirect_uri: REDIRECT,
        people: [],
        servers: [],
        requests: [],
      }),
    ),
  );
}

describe('DiscordSetupHelpPage', () => {
  it('walks through the steps with this home redirect address', async () => {
    serve();
    renderPage(<DiscordSetupHelpPage />);
    expect(
      screen.getByRole('heading', { name: 'How to set up the Discord application' }),
    ).toBeInTheDocument();
    for (const step of [
      'Step 1: register the application',
      'Step 2: the redirect address, Client ID and secret',
      'Step 3: the bot token (optional)',
      'Step 4: give them to OptiGate',
      "On the children's devices",
    ]) {
      expect(screen.getByRole('heading', { name: step })).toBeInTheDocument();
    }
    expect(await screen.findByText(REDIRECT)).toBeInTheDocument();
    expect(screen.getByText(/Join control works without any of this/)).toBeInTheDocument();
    expect(
      screen.getByText(/A schedule that blocks the Discord category stops Discord loading/),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '← Back to Discord' })).toHaveAttribute(
      'href',
      '/integrations/discord',
    );
  });

  it('opens Discord in a new tab without handing over the opener', () => {
    serve();
    renderPage(<DiscordSetupHelpPage />);
    const link = screen.getByRole('link', { name: 'Open the Developer Portal' });
    expect(link).toHaveAttribute('href', 'https://discord.com/developers/applications');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });
});
