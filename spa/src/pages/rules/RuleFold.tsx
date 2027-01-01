import Stack from '@mui/material/Stack';
import { type ReactNode, useEffect } from 'react';
import { useLocation } from 'react-router';

import { AtHomeOnly } from '@/components/AtHomeOnly';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { useUiStore } from '@/stores/uiStore';

import { rememberedAs, type RulesSection } from './sections';

/** A less-used part of a Rules tab: folded until a parent opens it, or
 *  until a link names it (its #hash, or `linked`). */
export function RuleFold({
  section,
  title,
  summary,
  linked = false,
  atHomeOnly = false,
  children,
}: {
  section: RulesSection;
  title: string;
  /** How it stands, in words, while it is folded. */
  summary: ReactNode;
  /** The address asks for it some other way than by its #hash. */
  linked?: boolean;
  atHomeOnly?: boolean;
  children: ReactNode;
}) {
  const id = rememberedAs(section);
  const { hash, key } = useLocation();
  const setSectionOpen = useUiStore((s) => s.setSectionOpen);
  const named = hash === `#${section}`;

  // Again on every visit to the link, which is what the key is for.
  useEffect(() => {
    if (named || linked) setSectionOpen(id, true);
    if (named) document.getElementById(section)?.scrollIntoView({ block: 'start' });
  }, [named, linked, key, id, section, setSectionOpen]);

  return (
    <RememberedAccordion id={id} anchor={section} heading="h2" title={title} summary={summary}>
      <Stack spacing={1.5}>{atHomeOnly ? <AtHomeOnly>{children}</AtHomeOnly> : children}</Stack>
    </RememberedAccordion>
  );
}
