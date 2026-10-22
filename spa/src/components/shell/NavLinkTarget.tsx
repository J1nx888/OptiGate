import { type AnchorHTMLAttributes, forwardRef } from 'react';
import { NavLink } from 'react-router';

import type { NavItem } from '@/navigation';

interface Props extends AnchorHTMLAttributes<HTMLAnchorElement> {
  item: NavItem;
  /** Passed by SideNav only so MUI's ButtonBase sees a link and doesn't add
   *  role="button"; the real target comes from `item`. */
  to?: string;
}

/** The router NavLink behind a sidebar entry (MUI's ListItemButton renders
 *  it as its `component`). */
export const NavLinkTarget = forwardRef<HTMLAnchorElement, Props>(function NavLinkTarget(
  { item, to: _to, children, ...rest },
  ref,
) {
  return (
    <NavLink ref={ref} to={item.to} {...rest}>
      {children}
    </NavLink>
  );
});
