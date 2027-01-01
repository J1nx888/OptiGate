import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

/** Names as a sentence has them: "Ava, Ben and Chloe". */
export function useNameList(): (names: string[]) => string {
  const { i18n } = useTranslation();
  return useMemo(() => {
    const format = new Intl.ListFormat(i18n.language, { style: 'long', type: 'conjunction' });
    return (names) => format.format(names);
  }, [i18n.language]);
}
