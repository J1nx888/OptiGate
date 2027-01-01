import Box from '@mui/material/Box';
import { useTheme } from '@mui/material/styles';
import useMediaQuery from '@mui/material/useMediaQuery';

import { type Home, useHomeQuery } from '@/api/endpoints/home';
import { QueryState } from '@/components/QueryState';

import { AlertsCard } from './AlertsCard';
import { AppsCard } from './AppsCard';
import { ChildCards } from './ChildCards';
import { HomeSearch } from './HomeSearch';
import { RequestsCard } from './RequestsCard';
import { SystemCard } from './SystemCard';

/** What a parent opens the app for (internal #771): each child right now, and
 *  everything that waits for an answer. */
export function HomePage() {
  const home = useHomeQuery();
  // From the first failed try on, through every later one.
  const cannotLoad =
    home.data === undefined && (home.failureCount > 0 || home.errorUpdateCount > 0);
  return (
    <>
      <HomeSearch />
      {/* These have their own data, and no banner says them on this page. */}
      {cannotLoad && <AlertsCard />}
      <QueryState query={home}>{(data) => <HomeParts home={data} />}</QueryState>
      {cannotLoad && <SystemCard home={null} />}
    </>
  );
}

/** Beside the other column where there is room; gone when nothing is in it. */
const COLUMN = { flex: 1, minWidth: 0, '&:empty': { display: 'none' } };

/** On a phone what waits comes first: that is what brought them here. */
function HomeParts({ home }: { home: Home }) {
  const theme = useTheme();
  const desktop = useMediaQuery(theme.breakpoints.up('md'));
  const children = <ChildCards people={home.children} />;
  const waiting = (
    <Box sx={{ display: { lg: 'flex' }, columnGap: 2, alignItems: 'flex-start' }}>
      <Box sx={COLUMN}>
        <AlertsCard />
        <RequestsCard home={home} />
      </Box>
      <Box sx={COLUMN}>
        <AppsCard apps={home.apps} />
        <SystemCard home={home} />
      </Box>
    </Box>
  );
  return desktop ? (
    <>
      {children}
      {waiting}
    </>
  ) : (
    <>
      {waiting}
      {children}
    </>
  );
}
