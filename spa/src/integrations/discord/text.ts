import { type IntegrationText, useIntegrationText } from '@/integrations/text';

/** The folder's own text (text.json). Its keys aren't in the compiled-in
 *  types; DiscordPage.test.tsx checks the page shows real words. */
export function useDiscordText(): IntegrationText {
  return useIntegrationText('discord');
}
