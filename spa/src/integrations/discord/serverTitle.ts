import { useDiscordText } from './text';

/** A server's name, or "Server <id>" when Discord hasn't named it. */
export function useServerTitle() {
  const t = useDiscordText();
  return (server: { name: string | null; server_id: string }) =>
    server.name ?? t('servers.unnamed', { id: server.server_id });
}
