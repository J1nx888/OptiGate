import { faChevronDown } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Accordion from '@mui/material/Accordion';
import AccordionDetails from '@mui/material/AccordionDetails';
import AccordionSummary from '@mui/material/AccordionSummary';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

import { useUiStore } from '@/stores/uiStore';

interface RememberedAccordionProps {
  /** Stable id; the open/closed state is remembered per browser under it. */
  id: string;
  title: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}

/** Replaces the legacy <details data-remember> (internal #33): a collapsible
 *  section whose open state survives reloads, per browser. */
export function RememberedAccordion({
  id,
  title,
  defaultOpen = false,
  children,
}: RememberedAccordionProps) {
  const expanded = useUiStore((s) => s.openSections[id]) ?? defaultOpen;
  const setSectionOpen = useUiStore((s) => s.setSectionOpen);
  return (
    <Accordion
      expanded={expanded}
      onChange={(_e, open) => {
        setSectionOpen(id, open);
      }}
      disableGutters
      variant="outlined"
    >
      <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
        <Typography component="span" sx={{ fontWeight: 600 }}>
          {title}
        </Typography>
      </AccordionSummary>
      <AccordionDetails>{children}</AccordionDetails>
    </Accordion>
  );
}
