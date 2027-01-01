import type { CrunchyrollSeries } from '@/api/endpoints/integrations';

import { ApprovedCard } from '../layout/ApprovedCard';
import { ShowRow } from './ShowRow';

/** Every approved show, whoever it is for. */
export function Shows({ shows }: { shows: CrunchyrollSeries[] }) {
  return (
    <ApprovedCard
      things={shows.map((show) => ({
        key: show.series_id,
        title: show.series_name,
        words: `${show.series_name} ${show.series_id}`,
        show,
      }))}
      row={({ show }) => <ShowRow show={show} />}
    />
  );
}
