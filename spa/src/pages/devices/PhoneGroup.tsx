import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { SectionNesting } from '@/components/sectionNesting';

import { type PhoneSection, rememberedAs } from './sections';

/** One folding group of a managed phone's page (internal #684): closed until a
 *  parent opens it, with how it stands on its header. */
export function PhoneGroup({
  section,
  summary,
  badges,
  homeOnly = false,
  children,
}: {
  section: PhoneSection;
  summary?: string;
  badges?: ReactNode;
  /** Something in it works only from the home network. */
  homeOnly?: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation('devices');
  return (
    <RememberedAccordion
      id={rememberedAs(section)}
      anchor={section}
      heading="h2"
      title={t(`sections.${section}`)}
      summary={summary}
      badges={badges}
    >
      <SectionNesting value={true}>
        {/* A line between the parts that are there: some draw nothing. */}
        <Stack
          sx={{
            gap: 2.5,
            '& > * + *': { borderTop: 1, borderColor: 'divider', pt: 2.5 },
          }}
        >
          {homeOnly && <AtHomeOnlyNote />}
          {children}
        </Stack>
      </SectionNesting>
    </RememberedAccordion>
  );
}
