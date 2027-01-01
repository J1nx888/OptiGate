import type { IconDefinition } from '@fortawesome/free-solid-svg-icons';
import {
  faBook,
  faCirclePlay,
  faClock,
  faComments,
  faGamepad,
  faGift,
  faGraduationCap,
  faHouse,
  faInbox,
  faMagnifyingGlass,
  faTowerBroadcast,
  faTv,
} from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Alert from '@mui/material/Alert';
import Badge from '@mui/material/Badge';
import BottomNavigation from '@mui/material/BottomNavigation';
import BottomNavigationAction from '@mui/material/BottomNavigationAction';
import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardActionArea from '@mui/material/CardActionArea';
import CardContent from '@mui/material/CardContent';
import Chip from '@mui/material/Chip';
import Container from '@mui/material/Container';
import Divider from '@mui/material/Divider';
import Link from '@mui/material/Link';
import Paper from '@mui/material/Paper';
import Skeleton from '@mui/material/Skeleton';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { DateTime } from 'luxon';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTimeIn } from '@/datetime/format';
import { KIDS_FOLDERS } from '@/integrations/kids';
import { hasIntegrationText, useIntegrationText } from '@/integrations/text';

import { AlertsBar } from './AlertsBar';
import {
  type ContentType,
  type KnownHome,
  type NowAndNext,
  type RulesInEffect,
  type ServiceTile,
  useHomeQuery,
  useRequestsQuery,
} from './api';
import { CheckScreen } from './CheckScreen';
import { EXTERNAL_REL } from './external';
import { NewsScreen } from './NewsScreen';
import { RequestsScreen } from './RequestsScreen';

type Section = 'home' | 'news' | 'check' | 'requests';

const HOME: Section = 'home';
const NEWS: Section = 'news';
const CHECK: Section = 'check';
const REQUESTS: Section = 'requests';

/**
 * A block page links to `/kids#check`, or `/kids#check=<site>` to have
 * that site looked up on arrival (internal #210). The server validates the
 * name exactly as it does one that was typed.
 */
const CHECK_ARRIVAL = /^#check(?:=(.*))?$/;

/** Tapping an alert opens `/kids#news` (internal #265). */
const NEWS_ARRIVAL = '#news';

/** What the push worker sends an open Kids Dashboard when an alert is tapped. */
const OPEN_NEWS_MESSAGE = 'optigate-open-news';

interface Arrival {
  section: Section;
  site: string;
}

function readArrival(): Arrival {
  if (window.location.hash === NEWS_ARRIVAL) {
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    return { section: NEWS, site: '' };
  }

  const match = CHECK_ARRIVAL.exec(window.location.hash);

  if (!match) return { section: HOME, site: '' };

  // Used once: a reload or the back button must not look it up again.
  window.history.replaceState(null, '', window.location.pathname + window.location.search);

  return { section: CHECK, site: safeDecode(match[1] ?? '') };
}

function safeDecode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return '';
  }
}

/** Room for the section bar, which stays at the bottom of the screen. */
const SECTION_BAR_HEIGHT = 56;

/** The Troubleshooting Page: server-rendered, at the kids' origin's root. */
const TROUBLESHOOTING_URL = '/';

const TYPE_ICONS: Record<ContentType, IconDefinition> = {
  video: faCirclePlay,
  streaming: faTv,
  live: faTowerBroadcast,
  chat: faComments,
  games: faGamepad,
  learning: faGraduationCap,
  books: faBook,
};

export function KidsApp() {
  const { t } = useTranslation('kids');
  const home = useHomeQuery();
  const [arrival] = useState(readArrival);
  const [section, setSection] = useState<Section>(arrival.section);

  useEffect(() => {
    const container = 'serviceWorker' in navigator ? navigator.serviceWorker : null;
    const openNews = (event: MessageEvent<{ type?: string } | null>) => {
      if (event.data?.type === OPEN_NEWS_MESSAGE) setSection(NEWS);
    };

    container?.addEventListener('message', openNews);

    return () => {
      container?.removeEventListener('message', openNews);
    };
  }, []);

  if (home.isPending) {
    return (
      <Container maxWidth="sm" sx={{ py: 3 }}>
        <Skeleton variant="text" width="50%" height={48} />
        <Skeleton variant="rounded" height={140} sx={{ mt: 2 }} />
      </Container>
    );
  }

  if (home.isError) {
    return (
      <Container maxWidth="sm" sx={{ py: 3 }}>
        <Alert severity="error">{t('errors.unreachable')}</Alert>
        <TroubleshootingLink />
      </Container>
    );
  }

  if (!home.data.known) {
    return (
      <Container maxWidth="sm" sx={{ py: 3 }}>
        <UnknownDevice />
        <TroubleshootingLink />
      </Container>
    );
  }

  return (
    <>
      <Container maxWidth="sm" component="main" sx={{ pt: 3, pb: `${SECTION_BAR_HEIGHT + 32}px` }}>
        <AlertsBar offer={home.data.alerts} />
        {section === HOME && <HomeScreen home={home.data} />}
        {section === NEWS && <NewsScreen zone={home.data.time_zone} />}
        {section === CHECK && <CheckScreen zone={home.data.time_zone} arrivedFor={arrival.site} />}
        {section === REQUESTS && <RequestsScreen />}
        <TroubleshootingLink />
      </Container>
      <SectionBar section={section} unseen={home.data.news_unseen} onChange={setSection} />
    </>
  );
}

function SectionBar({
  section,
  unseen,
  onChange,
}: {
  section: Section;
  unseen: number;
  onChange: (section: Section) => void;
}) {
  const { t } = useTranslation('kids');
  const requests = useRequestsQuery();
  const waiting = requests.data?.requests.filter((request) => request.state === 'waiting').length;

  return (
    <Paper
      component="nav"
      aria-label={t('nav.label')}
      elevation={3}
      square
      sx={{ position: 'fixed', bottom: 0, left: 0, right: 0 }}
    >
      <BottomNavigation
        showLabels
        value={section}
        onChange={(_event, value: Section) => {
          onChange(value);
        }}
        sx={{ height: SECTION_BAR_HEIGHT }}
      >
        <BottomNavigationAction
          value={HOME}
          label={t('nav.home')}
          icon={<FontAwesomeIcon icon={faHouse} aria-hidden />}
        />
        <BottomNavigationAction
          value={NEWS}
          label={t('nav.news')}
          aria-label={unseen ? t('nav.news_unseen') : t('nav.news')}
          sx={{ '& .MuiBottomNavigationAction-label': { whiteSpace: 'nowrap' } }}
          icon={
            // A mark, not a count: something is new until the screen is opened.
            <Badge badgeContent="!" invisible={!unseen} color="primary" aria-hidden>
              <FontAwesomeIcon icon={faGift} aria-hidden />
            </Badge>
          }
        />
        <BottomNavigationAction
          value={CHECK}
          label={t('nav.check')}
          icon={<FontAwesomeIcon icon={faMagnifyingGlass} aria-hidden />}
        />
        <BottomNavigationAction
          value={REQUESTS}
          label={waiting ? t('nav.requests_waiting', { count: waiting }) : t('nav.requests')}
          icon={<FontAwesomeIcon icon={faInbox} aria-hidden />}
        />
      </BottomNavigation>
    </Paper>
  );
}

function TroubleshootingLink() {
  const { t } = useTranslation('kids');

  return (
    <Typography sx={{ mt: 4 }}>
      <Link href={TROUBLESHOOTING_URL}>{t('troubleshooting')}</Link>
    </Typography>
  );
}

function UnknownDevice() {
  const { t } = useTranslation('kids');

  return (
    <>
      <Typography variant="h5" component="h1" sx={{ mb: 2 }}>
        {t('unknown.title')}
      </Typography>
      <Alert severity="info">{t('unknown.body')}</Alert>
    </>
  );
}

function HomeScreen({ home }: { home: KnownHome }) {
  const { t } = useTranslation('kids');

  return (
    <>
      <Typography variant="h5" component="h1">
        {home.person ? t('hello', { name: home.person }) : t('title')}
      </Typography>
      <Stack direction="row" spacing={1} sx={{ mt: 0.5, mb: 3, alignItems: 'center' }}>
        <Typography color="text.secondary">{home.device.name}</Typography>
        <Chip
          size="small"
          variant="outlined"
          color={home.device.status === 'filtered' ? 'success' : 'default'}
          label={t(`device.status.${home.device.status}`)}
        />
      </Stack>
      <RulesCard rules={home.rules} zone={home.time_zone} />
      <Tiles tiles={home.tiles} />
    </>
  );
}

function useList() {
  const { i18n } = useTranslation('kids');
  const format = new Intl.ListFormat(i18n.language, { style: 'long', type: 'conjunction' });

  return (items: string[]) => format.format(items);
}

function clock(iso: string, zone: string): string {
  return formatTimeIn(DateTime.fromISO(iso, { zone: 'utc' }).setZone(zone));
}

function RulesCard({ rules, zone }: { rules: NowAndNext; zone: string }) {
  const { t } = useTranslation('kids');
  const list = useList();
  const { now } = rules;
  const names = list(now.schedules.map((schedule) => schedule.name));
  const blocks = [...new Set(now.schedules.flatMap((schedule) => schedule.blocks))];
  const until = rules.until ? ` ${t('rules.until', { time: clock(rules.until, zone) })}` : '';

  const title =
    now.kind === 'paused'
      ? t('rules.paused.title')
      : now.kind === 'not_filtered'
        ? t('rules.not_filtered.title')
        : now.kind === 'none'
          ? t('rules.none.title')
          : names;

  const body =
    now.kind === 'paused'
      ? t('rules.paused.body')
      : now.kind === 'not_filtered'
        ? t('rules.not_filtered.body')
        : now.kind === 'none'
          ? t('rules.none.body')
          : now.kind === 'lockout'
            ? t('rules.lockout.body')
            : blocks.length > 0
              ? t('rules.blocks', { count: blocks.length, list: list(blocks) })
              : null;

  return (
    <Card variant="outlined" component="section" aria-labelledby="kids-rules-heading">
      <CardContent>
        <Typography
          id="kids-rules-heading"
          component="h2"
          variant="body2"
          color="text.secondary"
          sx={{ display: 'flex', alignItems: 'center', gap: 1 }}
        >
          <FontAwesomeIcon icon={faClock} aria-hidden />
          {t('rules.heading')}
        </Typography>
        <Typography variant="h6" component="p" sx={{ mt: 0.5 }}>
          {title}
          {until}
        </Typography>
        {body && <Typography color="text.secondary">{body}</Typography>}
        {rules.holiday && now.kind !== 'paused' && now.kind !== 'not_filtered' && (
          <Typography color="text.secondary">
            {t('rules.holiday', { name: rules.holiday.name })}
          </Typography>
        )}
        {rules.shifted && <Typography color="text.secondary">{t('rules.shifted')}</Typography>}
        {rules.next && rules.until && (
          <>
            <Divider sx={{ my: 1.5 }} />
            <Typography color="text.secondary">
              <NextChange next={rules.next} time={clock(rules.until, zone)} />
            </Typography>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function NextChange({ next, time }: { next: RulesInEffect; time: string }) {
  const { t } = useTranslation('kids');
  const list = useList();
  const names = list(next.schedules.map((schedule) => schedule.name));

  if (next.kind === 'lockout') return t('rules.next.lockout', { names, time });
  if (next.kind === 'schedules') return t('rules.next.schedules', { names, time });
  return t('rules.next.none', { time });
}

function Tiles({ tiles }: { tiles: ServiceTile[] }) {
  const { t } = useTranslation('kids');

  return (
    <Box component="section" aria-labelledby="kids-tiles-heading" sx={{ mt: 4 }}>
      <Typography id="kids-tiles-heading" variant="h6" component="h2" sx={{ mb: 1.5 }}>
        {t('tiles.heading')}
      </Typography>
      {tiles.length === 0 ? (
        <Typography color="text.secondary">{t('tiles.empty')}</Typography>
      ) : (
        <Box
          component="ul"
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(140px, 1fr))',
            gap: 1.5,
            listStyle: 'none',
            p: 0,
            m: 0,
          }}
        >
          {tiles.map((tile) => (
            <Box component="li" key={tile.key}>
              <Tile tile={tile} />
            </Box>
          ))}
        </Box>
      )}
      {tiles.map((tile) => (
        <FolderTileNote key={tile.key} tile={tile} />
      ))}
      {KIDS_FOLDERS.filter((folder) => tiles.some((tile) => tile.key === folder.key)).map(
        ({ key, Card }) => (
          <Card key={key} />
        ),
      )}
    </Box>
  );
}

/** An integration folder's own words under the tiles: how to use the
 *  service here (its text's `kids.tile.note`) and the tile's count
 *  (`kids.tile.count`). Nothing for a service that has neither. */
function FolderTileNote({ tile }: { tile: ServiceTile }) {
  const folderText = useIntegrationText(tile.key);
  const note = hasIntegrationText(tile.key, 'kids.tile.note') ? folderText('kids.tile.note') : null;
  const count =
    tile.count !== undefined && hasIntegrationText(tile.key, 'kids.tile.count')
      ? folderText('kids.tile.count', { count: tile.count })
      : null;
  if (!note && !count) return null;

  return (
    <Box sx={{ mt: 1.5 }}>
      {note && <Alert severity="info">{note}</Alert>}
      {count && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {count}
        </Typography>
      )}
    </Box>
  );
}

function Tile({ tile }: { tile: ServiceTile }) {
  const { t } = useTranslation('kids');

  const face = (
    <CardContent sx={{ textAlign: 'center', minHeight: 132, position: 'relative' }}>
      {tile.new > 0 && (
        <Chip
          size="small"
          color="primary"
          label={t('tiles.new', { count: tile.new })}
          sx={{ position: 'absolute', top: 8, right: 8 }}
        />
      )}
      <Box sx={{ fontSize: 32, color: tile.blocked ? 'text.secondary' : 'primary.main' }}>
        <FontAwesomeIcon icon={TYPE_ICONS[tile.content_type]} aria-hidden />
      </Box>
      <Typography sx={{ fontWeight: 600 }}>{tile.name}</Typography>
      <Typography variant="body2" color="text.secondary">
        {tile.blocked
          ? t(`tiles.blocked.${tile.blocked.kind}`, { name: tile.blocked.name })
          : t(`tiles.type.${tile.content_type}`)}
      </Typography>
    </CardContent>
  );

  // A blocked service is shown, with why, and leads nowhere.
  if (tile.blocked) {
    return <Card variant="outlined">{face}</Card>;
  }

  return (
    <Card variant="outlined">
      <CardActionArea
        component="a"
        href={tile.url}
        aria-label={t(tile.external ? 'tiles.open_site' : 'tiles.open', { name: tile.name })}
        rel={tile.external ? EXTERNAL_REL : undefined}
        target={tile.external ? '_blank' : undefined}
      >
        {face}
      </CardActionArea>
    </Card>
  );
}
