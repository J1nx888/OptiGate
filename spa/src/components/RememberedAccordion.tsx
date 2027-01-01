import { faChevronDown } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Accordion from '@mui/material/Accordion';
import AccordionDetails from '@mui/material/AccordionDetails';
import AccordionSummary from '@mui/material/AccordionSummary';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

import { useUiStore } from '@/stores/uiStore';

import { SCROLL_CLEARANCE } from './scrollClearance';

interface RememberedAccordionProps {
  /** Stable id; the open/closed state is remembered per browser under it. */
  id: string;
  title: ReactNode;
  /** One muted line beside the title, how the section stands. */
  summary?: ReactNode;
  /** Chips at the header's end, e.g. what waits for a parent. */
  badges?: ReactNode;
  /** The element id a link's #hash names. */
  anchor?: string;
  /** The header's heading level. */
  heading?: 'h2' | 'h3';
  defaultOpen?: boolean;
  /** Called once it is fully open, so what is in it has its place. */
  onOpened?: () => void;
  children: ReactNode;
}

/** Replaces the legacy <details data-remember> (internal #33): a collapsible
 *  section whose open state survives reloads, per browser. */
export function RememberedAccordion({
  id,
  title,
  summary,
  badges,
  anchor,
  heading = 'h3',
  defaultOpen = false,
  onOpened,
  children,
}: RememberedAccordionProps) {
  const expanded = useUiStore((s) => s.openSections[id]) ?? defaultOpen;
  const setSectionOpen = useUiStore((s) => s.setSectionOpen);
  return (
    <Accordion
      id={anchor}
      sx={{ scrollMarginTop: SCROLL_CLEARANCE }}
      expanded={expanded}
      onChange={(_e, open) => {
        setSectionOpen(id, open);
      }}
      disableGutters
      variant="outlined"
      slotProps={{ heading: { component: heading }, transition: { onEntered: onOpened } }}
    >
      <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
        <Stack
          component="span"
          direction="row"
          useFlexGap
          sx={{ flexGrow: 1, alignItems: 'center', flexWrap: 'wrap', columnGap: 1.5, mr: 1 }}
        >
          <Typography component="span" sx={{ fontWeight: 600 }}>
            {title}
          </Typography>
          {summary && (
            <Typography component="span" variant="body2" color="text.secondary">
              {summary}
            </Typography>
          )}
          {badges && (
            <Stack
              component="span"
              direction="row"
              useFlexGap
              sx={{ flexWrap: 'wrap', gap: 1, ml: 'auto' }}
            >
              {badges}
            </Stack>
          )}
        </Stack>
      </AccordionSummary>
      <AccordionDetails>{children}</AccordionDetails>
    </Accordion>
  );
}
