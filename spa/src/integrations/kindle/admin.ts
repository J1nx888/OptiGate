import type { AdminIntegration } from '@/integrations/admin';

/** Integrations > Amazon Kindle (the internal design notes). */
export const ADMIN: AdminIntegration = {
  key: 'kindle',
  pages: [
    { path: '', load: () => import('./KindlePage'), name: 'KindlePage' },
    { path: 'setup', load: () => import('./KindleSetupHelpPage'), name: 'KindleSetupHelpPage' },
  ],
};
