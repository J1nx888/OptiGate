import Link, { type LinkProps } from '@mui/material/Link';
import { Link as RouterLink } from 'react-router';

type AppLinkProps = Omit<LinkProps, 'href'> & { to: string };

/** An in-app link: the router's Link, styled as an MUI link. `to` is
 *  router-relative ("/users/3"). */
export function AppLink({ to, ...rest }: AppLinkProps) {
  return <Link component={RouterLink} to={to} {...rest} />;
}
