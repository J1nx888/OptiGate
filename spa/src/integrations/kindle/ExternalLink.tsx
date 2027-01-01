import Link from '@mui/material/Link';
import type { ReactNode } from 'react';

/** A link out of OptiGate, in a new tab. */
export function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </Link>
  );
}
