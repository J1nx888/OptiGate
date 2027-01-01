import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import { Fragment, type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { BulkToolbar } from '@/components/BulkToolbar';
import { HalfTickCheckbox } from '@/components/HalfTickCheckbox';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';
import { FindBox } from '@/pages/rules/FindBox';

/** Rows drawn before a parent asks for more. */
const ROWS_AT_ONCE = 50;

const NO_TICKS: ReadonlySet<string> = new Set();

interface ApprovedThing {
  /** Tells it from every other in the list. */
  key: string;
  title: string;
  /** What Find looks in. */
  words: string;
}

/** What is approved, one row each, with Find and "Select several". */
export function ApprovedCard<T extends ApprovedThing>({
  things,
  row,
  links,
  several,
}: {
  things: T[];
  /** `tick` is its tick box while several are being selected. */
  row: (thing: T, tick: ReactNode) => ReactNode;
  /** To other pages about them. */
  links?: ReactNode;
  /** What can be done to the ticked ones; left out, none can be ticked. */
  several?: (ticked: T[], clear: () => void) => ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const [find, setFind] = useState('');
  const [shown, setShown] = useState(ROWS_AT_ONCE);
  const [selecting, setSelecting] = useState(false);
  const [ticks, setTicks] = useState(NO_TICKS);

  const wanted = find.trim().toLowerCase();
  const found = things.filter((thing) => thing.words.toLowerCase().includes(wanted));
  const drawn = found.slice(0, shown);
  // Never one a parent can't see they ticked.
  const ticked = drawn.filter((thing) => ticks.has(thing.key));
  const clear = () => {
    setTicks(NO_TICKS);
  };
  const tick = (thing: T) => (
    <Checkbox
      size="small"
      sx={{ p: 0.5 }}
      checked={ticks.has(thing.key)}
      slotProps={{ input: { 'aria-label': t('page.select', { title: thing.title }) } }}
      onChange={(e) => {
        const next = new Set(ticks);
        if (e.target.checked) next.add(thing.key);
        else next.delete(thing.key);
        setTicks(next);
      }}
    />
  );

  return (
    <SectionCard
      title={t('page.approved')}
      actions={
        things.length > 0 && (
          <>
            {links}
            {several && (
              <Button
                size="small"
                variant="outlined"
                aria-pressed={selecting}
                onClick={() => {
                  clear();
                  setSelecting(!selecting);
                }}
              >
                {t('page.select_several')}
              </Button>
            )}
          </>
        )
      }
    >
      {things.length > 0 && <FindBox label={t('page.find')} value={find} onChange={setFind} />}
      {selecting && several && (
        <BulkToolbar
          countText={t('page.selected', { count: ticked.length })}
          leading={
            <FormControlLabel
              label={t('page.select_all')}
              control={
                <HalfTickCheckbox
                  all={drawn.length > 0 && ticked.length === drawn.length}
                  some={ticked.length > 0}
                  onChange={(on) => {
                    setTicks(on ? new Set(drawn.map((thing) => thing.key)) : NO_TICKS);
                  }}
                />
              }
            />
          }
        >
          {several(ticked, clear)}
        </BulkToolbar>
      )}
      {found.length > 0 ? (
        <ListRows label={t('page.approved')}>
          {drawn.map((thing) => (
            <Fragment key={thing.key}>{row(thing, selecting && tick(thing))}</Fragment>
          ))}
        </ListRows>
      ) : (
        <Hint>{t(things.length > 0 ? 'page.no_match' : 'page.nothing_approved')}</Hint>
      )}
      {found.length > shown && (
        <Stack direction="row" sx={{ alignItems: 'center', gap: 1 }}>
          <Button
            size="small"
            onClick={() => {
              setShown(shown + ROWS_AT_ONCE);
            }}
          >
            {t('page.show_more')}
          </Button>
          <Hint>{t('page.shown', { shown, count: found.length })}</Hint>
        </Stack>
      )}
    </SectionCard>
  );
}
