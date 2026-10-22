import Chip from '@mui/material/Chip';
import { useTranslation } from 'react-i18next';

/** A stored domain pattern the way the admin typed it; the server sends
 *  pattern_display + is_regex (matching.pattern_to_wildcard), so the
 *  wildcard/regex conversion never gets a second implementation. */
export function PatternText({ display, isRegex }: { display: string; isRegex: boolean }) {
  const { t } = useTranslation();
  return (
    <>
      <code>{display}</code>
      {isRegex && (
        <Chip
          size="small"
          label={t('pattern.regex')}
          title={t('pattern.regex_title')}
          sx={{ ml: 1 }}
        />
      )}
    </>
  );
}
