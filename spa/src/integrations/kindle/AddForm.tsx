import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { PeopleChoice } from '@/components/PeopleChoice';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useSettledValue } from '@/hooks/useSettledValue';
import { useServerText } from '@/i18n/useServerText';

import {
  kindleApi,
  kindleKeys,
  type KindlePerson,
  MAX_LINK_LENGTH,
  MAX_TITLE_LENGTH,
  usePastedBook,
} from './api';
import { ExternalLink } from './ExternalLink';
import { LIBRARY } from './links';
import { useKindleText } from './text';

/** A pasted Amazon link or a book's ID, approved for the people ticked.
 *  The title is the link's own words until the parent types one. */
export function AddForm({ people, onDone }: { people: KindlePerson[]; onDone: () => void }) {
  const t = useKindleText();
  const serverText = useServerText();
  const [link, setLink] = useState('');
  const [typed, setTyped] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [problem, setProblem] = useState('');
  const settled = useSettledValue(link.trim());
  const pasted = usePastedBook(settled);

  const add = useActionMutation({
    mutationFn: kindleApi.addBook,
    invalidate: [kindleKeys.view],
    onSuccess: onDone,
    onError: (error) => {
      if (error.field !== 'link') return false;
      setProblem(serverText(error));
      return true;
    },
  });
  const suggested = settled === link.trim() ? pasted.data?.title : null;
  const title = typed ?? suggested ?? '';

  return (
    <Stack
      component="form"
      spacing={1}
      aria-label={t('page.add')}
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate({ link, title, user_ids: [...chosen] });
      }}
    >
      <Hint>
        {t('books.hint')} <ExternalLink href={LIBRARY}>{t('books.library')}</ExternalLink>
      </Hint>
      <TextField
        autoComplete="off"
        label={t('books.link')}
        placeholder={t('books.link_placeholder')}
        value={link}
        error={problem !== ''}
        helperText={problem}
        slotProps={{ htmlInput: { maxLength: MAX_LINK_LENGTH } }}
        onChange={(e) => {
          setLink(e.target.value);
          setProblem('');
        }}
      />
      <TextField
        autoComplete="off"
        label={t('books.title_field')}
        value={title}
        slotProps={{ htmlInput: { maxLength: MAX_TITLE_LENGTH } }}
        onChange={(e) => {
          setTyped(e.target.value);
        }}
      />
      <Hint>{t('books.for_whom')}</Hint>
      <PeopleChoice
        label={t('books.for_whom')}
        people={people}
        chosen={chosen}
        onChange={setChosen}
      />
      <div>
        <Button
          type="submit"
          variant="contained"
          disabled={!link.trim() || chosen.size === 0 || add.isPending}
        >
          {t('books.approve')}
        </Button>
      </div>
    </Stack>
  );
}
