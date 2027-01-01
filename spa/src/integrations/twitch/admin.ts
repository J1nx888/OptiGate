import type { AdminIntegration } from '@/integrations/admin';

/** Integrations > Twitch (the internal design notes). */
export const ADMIN: AdminIntegration = {
  key: 'twitch',
  pages: [
    { path: '', load: () => import('./TwitchPage'), name: 'TwitchPage' },
    {
      path: 'broadcasts',
      load: () => import('./BroadcastsPage'),
      name: 'BroadcastsPage',
    },
    {
      path: 'setup',
      load: () => import('./TwitchSetupHelpPage'),
      name: 'TwitchSetupHelpPage',
    },
  ],
};
