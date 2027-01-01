import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Container from '@mui/material/Container';
import Link from '@mui/material/Link';
import Tab from '@mui/material/Tab';
import Tabs from '@mui/material/Tabs';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type Me, useMeQuery } from './api';
import { VideoGridSkeleton } from './Loading';
import { SECTIONS, type WatchSection } from './sections';

const KIDS_DASHBOARD_URL = '/kids';
const UNKNOWN = { available: false, reason: 'unknown', blocked_by: null } as const;

/** The Watch page: who is watching, then one section per integration the
 *  server reports (`me.integrations`). A single section fills the page; with
 *  more, each gets a tab. */
export function WatchApp({ sections = SECTIONS }: { sections?: readonly WatchSection[] }) {
  const { t } = useTranslation('watch');
  const me = useMeQuery();
  if (me.isPending) {
    return (
      <Container maxWidth="lg" sx={{ py: 2 }}>
        <VideoGridSkeleton />
      </Container>
    );
  }
  if (me.isError) {
    return (
      <Container sx={{ py: 3 }}>
        <Alert severity="error">{t('errors.unreachable')}</Alert>
      </Container>
    );
  }
  return (
    <Container maxWidth="lg" sx={{ py: 2 }}>
      <Typography variant="h5" component="h1">
        {me.data.name ? t('hello', { name: me.data.name }) : t('title')}
      </Typography>
      <Link href={KIDS_DASHBOARD_URL} sx={{ display: 'inline-block', mt: 0.5, mb: 2 }}>
        {t('kids_dashboard')}
      </Link>
      {!me.data.origin_ok && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {t('origin.wrong')} <Link href={me.data.watch_url}>{t('origin.open')}</Link>
        </Alert>
      )}
      <Sections me={me.data} sections={sections.filter((s) => s.key in me.data.integrations)} />
    </Container>
  );
}

/** The tab a link asked for: the kids dashboard's tile for a service
 *  links to /watch#<its key>. */
function linkedTab(sections: readonly WatchSection[]): number {
  const key = window.location.hash.slice(1);
  return Math.max(
    0,
    sections.findIndex((s) => s.key === key),
  );
}

function Sections({ me, sections }: { me: Me; sections: readonly WatchSection[] }) {
  const { t } = useTranslation('watch');
  const [open, setOpen] = useState(() => linkedTab(sections));
  const shown = sections[Math.min(open, sections.length - 1)];

  if (!shown) return <Alert severity="warning">{t('not_ready.no_sections')}</Alert>;

  const section = (s: WatchSection) => (
    <s.Section me={me} availability={me.integrations[s.key] ?? UNKNOWN} />
  );

  if (sections.length === 1) return section(shown);

  return (
    <>
      <Tabs
        value={sections.indexOf(shown)}
        onChange={(_, index: number) => {
          setOpen(index);
        }}
        aria-label={t('sections.label')}
        sx={{ mb: 2 }}
      >
        {sections.map((s) => (
          <Tab key={s.key} label={<s.Label />} />
        ))}
      </Tabs>
      <Box key={shown.key}>{section(shown)}</Box>
    </>
  );
}
