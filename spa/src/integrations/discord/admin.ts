import type { AdminIntegration } from '@/integrations/admin';

/** Integrations > Discord (the internal design notes). */
export const ADMIN: AdminIntegration = {
  key: 'discord',
  pages: [
    { path: '', load: () => import('./DiscordPage'), name: 'DiscordPage' },
    { path: 'setup', load: () => import('./DiscordSetupHelpPage'), name: 'DiscordSetupHelpPage' },
  ],
};
