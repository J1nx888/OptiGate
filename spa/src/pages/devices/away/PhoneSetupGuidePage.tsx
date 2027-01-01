import Box from '@mui/material/Box';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { AWAY_PATH, useAwayQuery } from '@/api/endpoints/awayFromHome';
import { AppLink } from '@/components/AppLink';
import { SCROLL_CLEARANCE } from '@/components/scrollClearance';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useScrollToHash } from '@/hooks/useScrollToHash';

import { SetupKitLinks } from './SetupKit';

const FIX_ID = 'fix';

// Each part's steps, in order.
const NEEDS = [
  'guide.needs.away',
  'guide.needs.app',
  'guide.needs.phone',
  'guide.needs.computer',
  'guide.needs.cable',
  'guide.needs.passwords',
  'guide.needs.time',
] as const;
const ACCOUNT_STEPS = [
  'guide.accounts.open',
  'guide.accounts.remove',
  'guide.accounts.extra',
] as const;
const DEBUGGING_STEPS = [
  'guide.debugging.about',
  'guide.debugging.build',
  'guide.debugging.developer',
  'guide.debugging.usb',
  'guide.debugging.plug',
] as const;
const KIT_STEPS = [
  'guide.kit.unpack',
  'guide.kit.start_windows',
  'guide.kit.start_mac',
  'guide.kit.tools',
  'guide.kit.allow',
  'guide.kit.follow',
] as const;
const CONNECT_STEPS = [
  'guide.connect.wifi',
  'guide.connect.recovery',
  'guide.connect.show_qr',
  'guide.connect.scan',
] as const;
const ACCOUNT_BACK_STEPS = [
  'guide.account_back.add',
  'guide.account_back.finish',
  'guide.account_back.background',
] as const;
const FINISH_POINTS = [
  'guide.finish.unplug',
  'guide.finish.other_apps',
  'guide.finish.check',
] as const;
const FIX_STEPS = ['guide.fix.debugging', 'guide.fix.run', 'guide.fix.wait'] as const;
const PROBLEMS = [
  ['guide.problems.download.seen', 'guide.problems.download.do'],
  ['guide.problems.waiting.seen', 'guide.problems.waiting.do'],
  ['guide.problems.no_prompt.seen', 'guide.problems.no_prompt.do'],
  ['guide.problems.accounts.seen', 'guide.problems.accounts.do'],
  ['guide.problems.users.seen', 'guide.problems.users.do'],
  ['guide.problems.other_owner.seen', 'guide.problems.other_owner.do'],
  ['guide.problems.supervision_loop.seen', 'guide.problems.supervision_loop.do'],
  ['guide.problems.full.seen', 'guide.problems.full.do'],
  ['guide.problems.linux.seen', 'guide.problems.linux.do'],
  ['guide.problems.policy.seen', 'guide.problems.policy.do'],
  ['guide.problems.other.seen', 'guide.problems.other.do'],
] as const;

function List({ ordered, items }: { ordered: boolean; items: ReactNode[] }) {
  return (
    <Box component={ordered ? 'ol' : 'ul'} sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
      {items.map((item, index) => (
        <li key={index}>{item}</li>
      ))}
    </Box>
  );
}

/** Integrations > Away from home > Set up a phone: the same steps as
 *  docs/features/phone-setup.md, for a parent without a developer's tools.
 *  The kit's scripts point at these part numbers; keep the three in step. */
export function PhoneSetupGuidePage() {
  const { t } = useTranslation('away');
  const away = useAwayQuery();
  // The steps are there from the start ("#fix" from a device page's notice).
  useScrollToHash(true);
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to={AWAY_PATH}>{t('guide.back')}</AppLink>
      </Box>
      <SectionCard title={t('guide.title')}>
        <Typography>{t('guide.intro')}</Typography>
        <Typography variant="subtitle1" component="h3">
          {t('guide.needs.title')}
        </Typography>
        <List ordered={false} items={NEEDS.map((key) => t(key))} />
        <Hint>{t('guide.kept')}</Hint>
      </SectionCard>

      <SectionCard title={t('guide.supervision.title')}>
        <Typography>{t('guide.supervision.text')}</Typography>
      </SectionCard>

      <SectionCard title={t('guide.accounts.title')}>
        <Hint>{t('guide.accounts.why')}</Hint>
        <List ordered items={ACCOUNT_STEPS.map((key) => t(key))} />
      </SectionCard>

      <SectionCard title={t('guide.debugging.title')}>
        <List ordered items={DEBUGGING_STEPS.map((key) => t(key))} />
      </SectionCard>

      <SectionCard title={t('guide.kit.title')}>
        <Typography>{t('guide.kit.download')}</Typography>
        {away.data && <SetupKitLinks appReady={away.data.app !== null} guide={false} />}
        <List ordered items={KIT_STEPS.map((key) => t(key))} />
      </SectionCard>

      <SectionCard title={t('guide.connect.title')}>
        <List ordered items={CONNECT_STEPS.map((key) => t(key))} />
        <Hint>{t('guide.connect.changed')}</Hint>
      </SectionCard>

      <SectionCard title={t('guide.account_back.title')}>
        <List ordered items={ACCOUNT_BACK_STEPS.map((key) => t(key))} />
      </SectionCard>

      <SectionCard title={t('guide.finish.title')}>
        <List ordered={false} items={FINISH_POINTS.map((key) => t(key))} />
      </SectionCard>

      <Box component="section" id={FIX_ID} sx={{ scrollMarginTop: SCROLL_CLEARANCE }}>
        <SectionCard title={t('guide.fix.title')}>
          <Hint>{t('guide.fix.when')}</Hint>
          <List ordered items={FIX_STEPS.map((key) => t(key))} />
        </SectionCard>
      </Box>

      <SectionCard title={t('guide.problems.title')}>
        <Table size="small" aria-label={t('guide.problems.title')}>
          <TableHead>
            <TableRow>
              <TableCell>{t('guide.problems.seen')}</TableCell>
              <TableCell>{t('guide.problems.do')}</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {PROBLEMS.map(([seen, fix]) => (
              <TableRow key={seen}>
                <TableCell>{t(seen)}</TableCell>
                <TableCell>{t(fix)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </SectionCard>
    </>
  );
}
