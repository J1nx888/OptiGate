import type { ReactNode } from 'react';

import type { CoverageGap } from '@/api/endpoints/users';
import { zoneAbbreviation } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { gapLabel } from '@/schedules/windowLabel';

import { Hint } from './SectionCard';

/** One hint per target with uncovered time this week, its spans formatted
 *  in the household zone and named ("Mon 8:00 PM–8:30 PM, Tue 10:00 PM–12:00
 *  AM EDT": without the zone, a gap read as UTC once looked like the wrong
 *  hours). The caller supplies the sentence, which differs per page. */
export function CoverageGapsHint({
  gaps,
  children,
}: {
  gaps: CoverageGap[];
  children: (spans: string, gap: CoverageGap) => ReactNode;
}) {
  const zone = useHouseholdZone();
  return (
    <>
      {gaps.map((g) => (
        <Hint key={`${g.kind}:${g.id}`}>
          {children(
            `${g.gaps.map((s) => gapLabel(s.start, s.end, zone)).join(', ')} ${zoneAbbreviation(zone)}`,
            g,
          )}
        </Hint>
      ))}
    </>
  );
}
