/** The locale dates and times are formatted in: the browser's own
 *  (navigator.languages), so an en-US browser gets 10/02/2026 and 6:00 PM
 *  and an en-GB one 02/10/2026 and 18:00 (owner decision 2026-10-02). Only
 *  when it is the UI language's region variant, so day and month names
 *  never come out in a different language from the rest of the page. */
export function formattingLocale(uiLanguage: string): string {
  const preferred =
    typeof navigator === 'undefined'
      ? []
      : navigator.languages.length
        ? navigator.languages
        : [navigator.language];
  const base = uiLanguage.split('-')[0]?.toLowerCase();
  return preferred.find((tag) => tag.split('-')[0]?.toLowerCase() === base) ?? uiLanguage;
}
