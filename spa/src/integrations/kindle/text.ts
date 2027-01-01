import { type IntegrationText, useIntegrationText } from '@/integrations/text';

/** The folder's own text (text.json). Its keys aren't in the compiled-in
 *  types; KindlePage.test.tsx checks the page shows real words. */
export function useKindleText(): IntegrationText {
  return useIntegrationText('kindle');
}

/** A book's title, or "Book <ID>" when nobody gave it one. */
export function useBookTitle() {
  const t = useKindleText();
  return (book: { title: string | null; asin: string }) =>
    book.title ?? t('books.unnamed', { asin: book.asin });
}
