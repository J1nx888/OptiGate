import { type AnchorHTMLAttributes, forwardRef } from 'react';
import { Link, useMatch } from 'react-router';

import type { NavPage } from '@/navigation';

import { useRouteTitleKey } from './useRouteTitleKey';

interface Props extends AnchorHTMLAttributes<HTMLAnchorElement> {
  item: NavPage;
  /** Passed by SideNav only so MUI's ButtonBase sees a link and doesn't add
   *  role="button"; the real target comes from `item`. */
  to?: string;
}

/** The router link behind a sidebar entry (MUI's ListItemButton renders it
 *  as its `component`). It says it is current on the pages under its own
 *  address, and on a detail page with another one (/schedules/3 is one of
 *  Rules'), which a NavLink can't. */
export const NavLinkTarget = forwardRef<HTMLAnchorElement, Props>(function NavLinkTarget(
  { item, to: _to, children, ...rest },
  ref,
) {
  const isHere = useMatch({ path: item.to, end: false }) !== null;
  const isItsPage = useRouteTitleKey() === item.key;
  return (
    <Link
      ref={ref}
      to={item.to}
      {...rest}
      aria-current={isHere ? 'page' : isItsPage ? 'true' : undefined}
    >
      {children}
    </Link>
  );
});
