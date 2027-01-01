import { type IntegrationText, useIntegrationText } from '@/integrations/text';

/** The folder's own text (text.json), for the shared pieces too, whose
 *  keys sit at its top as YouTube's sit under `youtube.`. Its keys aren't
 *  in the compiled-in types; text.test.ts checks the shared ones. */
export function useTwitchText(): IntegrationText {
  return useIntegrationText('twitch');
}
