import Link from '@mui/material/Link';

/** A Twitch login, as the server checked it; anything else isn't linked. */
const LOGIN = /^[a-z0-9_]{1,25}$/;

/** A channel's name, opening its page on twitch.tv in a new tab; plain text
 *  on a request made before the login was kept. */
export function ChannelLink({ login, children }: { login: string | null; children: string }) {
  if (!login || !LOGIN.test(login)) return <>{children}</>;
  return (
    <Link
      href={`https://www.twitch.tv/${encodeURIComponent(login)}`}
      target="_blank"
      rel="noopener noreferrer"
    >
      {children}
    </Link>
  );
}
