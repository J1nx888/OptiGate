import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { BlockedCategoryRow } from '@/api/endpoints/users';
import { categoryHref } from '@/schedules/links';

import { AppLink } from './AppLink';
import { Hint } from './SectionCard';

/** Category names, each linked to its page, flagged when the server says
 *  it blocks less than it says (an empty category). */
export function CategoryNames({
  rows,
  from,
  suffix,
}: {
  rows: BlockedCategoryRow[];
  from: string;
  /** Extra text after a name, e.g. how it reaches them. */
  suffix?: (r: BlockedCategoryRow) => string | null;
}) {
  const { t } = useTranslation('schedules');
  return (
    <Stack
      component="span"
      direction="row"
      useFlexGap
      sx={{ display: 'inline-flex', flexWrap: 'wrap', columnGap: 1.5, rowGap: 0.5 }}
    >
      {rows.map((r) =>
        r.category ? (
          <span key={`${String(r.category.id)}-${String(r.schedule_id ?? 0)}`}>
            <AppLink to={categoryHref(r.category.id, from)}>{r.category.name}</AppLink>
            {suffix?.(r) && (
              <Hint component="span" sx={{ ml: 0.5 }}>
                {suffix(r)}
              </Hint>
            )}
            {r.note && (
              <Hint
                component="span"
                color="warning.main"
                sx={{ ml: 0.5 }}
                title={t(`blocked.notes.${r.note}_title`)}
              >
                {t('blocked.note_paren', { note: t(`blocked.notes.${r.note}`) })}
              </Hint>
            )}
          </span>
        ) : null,
      )}
    </Stack>
  );
}
