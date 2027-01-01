import { useTranslation } from 'react-i18next';

import type { SiteRow } from '@/api/endpoints/domains';
import { PatternText } from '@/components/PatternText';
import type { RuleRow } from '@/pages/rules/RuleTable';
import { useWho } from '@/pages/rules/useWho';

/** What a site's rule lets through, in words. */
function useSiteWords() {
  const { t } = useTranslation('domains');
  return (row: SiteRow): string => {
    switch (row.type) {
      case 'always_allow':
        return t('words.always');
      case 'always_allow_group':
        return t('words.group', { always: t('words.always'), count: row.site_count });
      case 'site':
        // A site checked by page opens only the pages on its list.
        return row.mode === 'bump'
          ? t('words.pages', { count: row.page_count })
          : t(`words.${row.mode}`);
    }
  };
}

/** A site, or a group of always-allowed ones, as a row of the list. */
export function useSiteRow() {
  const { t } = useTranslation('domains');
  const words = useSiteWords();
  const who = useWho();
  return (row: SiteRow): RuleRow => {
    const shared = { who: who(row.applies_to) };
    if (row.type === 'always_allow_group') {
      return {
        ...shared,
        id: `group:${String(row.id)}`,
        name: row.name,
        title: row.name,
        says: (
          <>
            <div>{words(row)}</div>
            {row.found.length > 0 && <div>{t('words.found', { sites: row.found.join(', ') })}</div>}
          </>
        ),
        to: `/allowlist-groups/${String(row.id)}`,
      };
    }
    const always = row.type === 'always_allow';
    return {
      ...shared,
      // Only a site with a rule of its own can be ticked (rulesOnly), and
      // that is done by its number.
      id: always ? `always:${String(row.id)}` : row.id,
      name: <PatternText display={row.pattern_display} isRegex={row.is_regex} />,
      title: row.pattern_display,
      says: (
        <>
          <div>{words(row)}</div>
          {row.note && <div>{row.note}</div>}
        </>
      ),
      to: `${always ? '/allowlist' : '/domains'}/${String(row.id)}`,
    };
  };
}
