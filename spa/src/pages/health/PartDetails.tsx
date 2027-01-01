import { faChevronDown } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Accordion from '@mui/material/Accordion';
import AccordionDetails from '@mui/material/AccordionDetails';
import AccordionSummary from '@mui/material/AccordionSummary';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { AreaStatus } from '@/api/endpoints/health';
import { looseT } from '@/i18n/looseT';

import { PartCards } from './PartCards';

/** What a part's row opens: what its state means for the family and what to
 *  do about it, then its cards. A part that is fine has only the cards. */
export function PartDetails({ part }: { part: AreaStatus }) {
  const { t } = useTranslation('health');
  const advice = looseT(t, `overview.advice.${part.area}.${part.state}`, '');
  return (
    <Stack spacing={1.5}>
      {advice && <Typography>{advice}</Typography>}
      {/* An open Accordion drops the margin the Stack gives it. */}
      <div>
        <Accordion
          defaultExpanded={!advice}
          disableGutters
          variant="outlined"
          slotProps={{ heading: { component: 'h3' }, transition: { unmountOnExit: true } }}
        >
          <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
            <Typography component="span" sx={{ fontWeight: 600 }}>
              {t('overview.technical_details')}
            </Typography>
          </AccordionSummary>
          <AccordionDetails>
            <PartCards area={part.area} page={part.page} />
          </AccordionDetails>
        </Accordion>
      </div>
    </Stack>
  );
}
