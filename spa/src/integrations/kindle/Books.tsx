import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ItemLink } from '@/components/ItemLink';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ApprovedCard } from '@/pages/integrations/layout/ApprovedCard';
import { ApprovedRow } from '@/pages/integrations/layout/ApprovedRow';
import { PeopleRow } from '@/pages/integrations/layout/PeopleRow';
import { useNameList } from '@/pages/integrations/layout/useNameList';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { kindleApi, type KindleBook, kindleKeys, type KindlePerson, MAX_TITLE_LENGTH } from './api';
import { ExternalLink } from './ExternalLink';
import { LIBRARY } from './links';
import { useBookTitle, useKindleText } from './text';

/** The approved books, each with the children it is approved for. No
 *  covers: the admin pages load nothing from Amazon (D1). */
export function Books({ books, people }: { books: KindleBook[]; people: KindlePerson[] }) {
  const t = useKindleText();
  const bookTitle = useBookTitle();
  const things = books.map((book) => ({
    book,
    key: book.asin,
    title: bookTitle(book),
    words: `${bookTitle(book)} ${book.asin}`,
  }));
  return (
    <ApprovedCard
      things={things}
      links={<ExternalLink href={LIBRARY}>{t('books.library')}</ExternalLink>}
      row={({ book, title }, tick) => <Row book={book} title={title} people={people} tick={tick} />}
    />
  );
}

function Row({
  book,
  title,
  people,
  tick,
}: {
  book: KindleBook;
  title: string;
  people: KindlePerson[];
  tick: ReactNode;
}) {
  const t = useKindleText();
  const { t: shared } = useTranslation('integrations');
  const names = useNameList()(book.people.map((person) => person.display_name));
  const confirm = useConfirm();
  const invalidate = [kindleKeys.view];
  const edit = useActionMutation({ mutationFn: kindleApi.editBook, invalidate });
  const remove = useActionMutation({ mutationFn: kindleApi.removeBook, invalidate });
  const askRemove = async () => {
    const ok = await confirm({
      title: t('books.remove_title', { title }),
      body: t('books.remove_body', { names }),
      confirmLabel: t('books.remove'),
      destructive: true,
    });
    if (ok) remove.mutate(book.asin);
  };
  /** The server takes both parts of a book at once. */
  const save = (change: Partial<{ title: string; user_ids: number[] }>) => {
    edit.mutate({
      asin: book.asin,
      title: book.title ?? '',
      user_ids: book.people.map((person) => person.id),
      ...change,
    });
  };
  return (
    <ApprovedRow
      title={title}
      link={
        <ItemLink integration="kindle" kind="book" id={book.asin}>
          {title}
        </ItemLink>
      }
      tick={tick}
      state={sentences([shared('page.for', { names }), book.title === null && t('books.no_title')])}
      actions={
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          aria-label={t('books.remove_for', { title })}
          onClick={() => void askRemove()}
        >
          {t('books.remove')}
        </Button>
      }
    >
      <PeopleRow
        title={title}
        people={people}
        approvedFor={book.people}
        busy={edit.isPending}
        onSave={(userIds) => {
          save({ user_ids: userIds });
        }}
      />
      <ChangeRow
        title={t('books.title_field')}
        what={t('books.title_of', { title })}
        state={t('books.id', { asin: book.asin })}
      >
        <TitleForm
          title={book.title ?? ''}
          busy={edit.isPending}
          onSave={(typed) => {
            save({ title: typed });
          }}
        />
      </ChangeRow>
    </ApprovedRow>
  );
}

function TitleForm({
  title,
  busy,
  onSave,
}: {
  title: string;
  busy: boolean;
  onSave: (title: string) => void;
}) {
  const t = useKindleText();
  const { t: shared } = useTranslation('integrations');
  const [typed, setTyped] = useStateWhile(title, title);
  return (
    <Stack
      component="form"
      direction="row"
      useFlexGap
      sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center', pt: 0.5 }}
      onSubmit={(e) => {
        e.preventDefault();
        onSave(typed);
      }}
    >
      <TextField
        size="small"
        autoComplete="off"
        label={t('books.title_field')}
        value={typed}
        slotProps={{ htmlInput: { maxLength: MAX_TITLE_LENGTH } }}
        onChange={(e) => {
          setTyped(e.target.value);
        }}
        sx={{ flexGrow: 1, maxWidth: 480 }}
      />
      <Button type="submit" size="small" variant="contained" disabled={busy}>
        {shared('page.save')}
      </Button>
    </Stack>
  );
}
