import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import { Fragment, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import {
  type AreaStatus,
  type HealthSummaryView,
  type Tone,
  useHealthQuery,
} from '@/api/endpoints/health';
import { StatusChip, type StatusTone } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint, SectionCard } from '@/components/SectionCard';
import { looseT } from '@/i18n/looseT';
import { ListRows } from '@/components/rows/ListRow';
import { PartsRow } from '@/components/rows/PartsRow';
import { useUiStore } from '@/stores/uiStore';

import { InterceptionSwitchCard } from './InterceptionSwitchCard';
import { PartDetails } from './PartDetails';

const CHIP: Record<Tone, StatusTone> = {
  ok: 'allowed',
  warn: 'pending',
  bad: 'blocked',
  off: 'neutral',
};

/** Where the browser remembers whether the working parts are open. */
const WORKING_PARTS = 'system-working-parts';

/** How the box is doing: what needs a look first, then the parts that work,
 *  folded, then the switch for the whole house. Refreshes every 15 s. */
export function HealthTab() {
  const { t } = useTranslation('health');
  const query = useHealthQuery('overview');
  return (
    <QueryState query={query}>
      {(view) => (
        <>
          <ToLookAt view={view} />
          <WorkingParts parts={view.summary.filter((a) => a.tone === 'ok' || a.tone === 'off')} />
          <WholeHouseSwitch view={view} />
          <Hint>{t('refreshing')}</Hint>
        </>
      )}
    </QueryState>
  );
}

function ToLookAt({ view }: { view: HealthSummaryView }) {
  const { t } = useTranslation('health');
  const bad = view.summary.filter((a) => a.tone === 'bad');
  const warn = view.summary.filter((a) => a.tone === 'warn');
  if (!bad.length && !warn.length) {
    return (
      <Alert severity="success" sx={{ mb: 2 }}>
        {t('overview.ok')}
      </Alert>
    );
  }
  const title = [
    bad.length > 0 && t('overview.bad', { count: bad.length }),
    warn.length > 0 && t('overview.warn', { count: warn.length }),
  ]
    .filter(Boolean)
    .join(' ');
  return (
    <SectionCard title={title}>
      <PartRows label={title} parts={[...bad, ...warn]} />
    </SectionCard>
  );
}

/** The parts nothing is wrong with, and those that are off or not set up.
 *  A link to one of them unfolds them. */
function WorkingParts({ parts }: { parts: AreaStatus[] }) {
  const { t } = useTranslation('health');
  const { hash, key } = useLocation();
  const setSectionOpen = useUiStore((s) => s.setSectionOpen);
  const named = parts.some((part) => hash === `#${part.anchor}`);
  useEffect(() => {
    if (named) setSectionOpen(WORKING_PARTS, true);
  }, [named, key, setSectionOpen]);

  // A row scrolls to itself, but while this unfolds it is still moving.
  const shownFor = useRef<string | null>(null);
  const showNamed = () => {
    if (!named || shownFor.current === key) return;
    shownFor.current = key;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
  };

  if (!parts.length) return null;
  const off = parts.filter((part) => part.tone === 'off').length;
  const title = t('overview.working', { count: parts.length - off });
  return (
    <Box sx={{ mb: 2 }}>
      <RememberedAccordion
        id={WORKING_PARTS}
        heading="h2"
        title={title}
        onOpened={showNamed}
        summary={off > 0 && t('overview.not_used', { count: off })}
      >
        <PartRows label={title} parts={parts} />
      </RememberedAccordion>
    </Box>
  );
}

function PartRows({ label, parts }: { label: string; parts: AreaStatus[] }) {
  return (
    <ListRows label={label}>
      {parts.map((part) => (
        <PartRow key={part.area} part={part} />
      ))}
    </ListRows>
  );
}

function PartRow({ part }: { part: AreaStatus }) {
  const { t } = useTranslation('health');
  const name = t(`overview.areas.${part.area}`);
  const fine = part.tone === 'ok' || part.tone === 'off';
  return (
    <PartsRow
      // Live monitoring is shown on the network card, which has the name.
      anchor={part.area === 'nic_live' ? undefined : part.anchor}
      title={name}
      state={<State part={part} />}
      aside={<StatusChip tone={CHIP[part.tone]} label={t(`overview.tone.${part.tone}`)} />}
      parts={[
        {
          id: part.area,
          button: fine ? t('overview.see_details') : t('overview.what_to_do'),
          name: fine
            ? t('overview.see_details_aria', { name })
            : t('overview.what_to_do_aria', { name }),
          content: <PartDetails part={part} />,
        },
      ]}
    />
  );
}

/** How the part stands ("The DNS server isn't answering.") and what it touches. */
function State({ part }: { part: AreaStatus }) {
  const { t } = useTranslation('health');
  return (
    <>
      {looseT(t, `overview.states.${part.area}.${part.state}`, part.state, {
        ...part.params,
        count: part.count,
      })}
      {part.tone !== 'ok' && part.items.length > 0 && (
        <>
          {' '}
          {t('overview.affected')}{' '}
          {part.items.map((item, index) => (
            <Fragment key={item}>
              {index > 0 && ', '}
              <code>{item}</code>
            </Fragment>
          ))}
        </>
      )}
    </>
  );
}

/** Nothing to turn off while the filtering layer itself doesn't run. */
function WholeHouseSwitch({ view }: { view: HealthSummaryView }) {
  const filtering = view.summary.find((part) => part.area === 'filtering');
  if (filtering?.state === 'not_running' && !view.interception_off) return null;
  return <InterceptionSwitchCard off={view.interception_off} />;
}
