import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import { type ReactNode, useEffect, useState } from 'react';
import { useLocation } from 'react-router';

import { SCROLL_CLEARANCE } from '@/components/scrollClearance';
import { SectionNesting } from '@/components/sectionNesting';
import { ListRow } from '@/components/rows/ListRow';

/** Something a row opens under itself, and the button that does. */
export interface RowPart {
  id: string;
  button: string;
  /** The button's name in full, for a screen reader. */
  name: string;
  content: ReactNode;
}

/** One line of a list: how a thing stands, and buttons that open its parts,
 *  one at a time. A link's #hash opens the first. */
export function PartsRow({
  anchor,
  title,
  state,
  aside,
  parts,
}: {
  /** The #hash that names it. */
  anchor?: string;
  title: ReactNode;
  state?: ReactNode;
  /** A chip, or a button that acts at once. */
  aside?: ReactNode;
  parts: RowPart[];
}) {
  const { hash, key: visit } = useLocation();
  const named = anchor !== undefined && hash === `#${anchor}`;
  const [open, setOpen] = useState<string | null>(null);
  const [openedFor, setOpenedFor] = useState<string | null>(null);
  // Again on every visit to the link, which is what the key is for.
  if (named && openedFor !== visit) {
    setOpenedFor(visit);
    setOpen(parts[0]?.id ?? null);
  }
  useEffect(() => {
    if (named) document.getElementById(anchor)?.scrollIntoView({ block: 'start' });
  }, [named, anchor, visit]);

  return (
    <ListRow
      hint={state}
      actions={
        <>
          {aside}
          {parts.map((part) => (
            <Button
              key={part.id}
              size="small"
              variant="outlined"
              aria-expanded={open === part.id}
              aria-label={part.name}
              onClick={() => {
                setOpen(open === part.id ? null : part.id);
              }}
            >
              {part.button}
            </Button>
          ))}
        </>
      }
      below={parts.map((part) => (
        <Collapse key={part.id} in={open === part.id} unmountOnExit>
          <SectionNesting value={true}>
            <Box sx={{ pb: 1 }}>{part.content}</Box>
          </SectionNesting>
        </Collapse>
      ))}
    >
      {anchor ? (
        <Box
          component="span"
          id={anchor}
          sx={{ display: 'inline-block', scrollMarginTop: SCROLL_CLEARANCE }}
        >
          {title}
        </Box>
      ) : (
        title
      )}
    </ListRow>
  );
}
