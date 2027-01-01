import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { type ChoosablePerson, PeopleChoice } from '@/components/PeopleChoice';
import { Hint } from '@/components/SectionCard';
import { useStateWhile } from '@/hooks/useStateWhile';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { useNameList } from './useNameList';

interface PeopleRowProps {
  /** The approved thing. */
  title: string;
  /** Every child it could be for. */
  people: ChoosablePerson[];
  approvedFor: ChoosablePerson[];
  busy: boolean;
  onSave: (userIds: number[]) => void;
}

/** Which children an approved thing is for, as a row of its settings: for
 *  an integration that approves for children only, not for groups or
 *  devices (WhoRow). */
export function PeopleRow(props: PeopleRowProps) {
  const { t } = useTranslation('integrations');
  const names = useNameList();
  const { title, approvedFor } = props;
  return (
    <ChangeRow
      title={t('page.who')}
      what={t('page.who_title', { title })}
      state={names(approvedFor.map((person) => person.display_name))}
    >
      <PeopleForm {...props} />
    </ChangeRow>
  );
}

function PeopleForm({ people, approvedFor, busy, onSave }: PeopleRowProps) {
  const { t } = useTranslation('integrations');
  const stored = approvedFor.map((person) => person.id);
  const [chosen, setChosen] = useStateWhile(stored.join(), new Set(stored));
  return (
    <Stack spacing={1}>
      <PeopleChoice label={t('page.who')} people={people} chosen={chosen} onChange={setChosen} />
      <Hint>{t('page.nobody_ticked')}</Hint>
      <Box>
        <Button
          variant="contained"
          size="small"
          disabled={busy}
          onClick={() => {
            onSave([...chosen]);
          }}
        >
          {t('page.save')}
        </Button>
      </Box>
    </Stack>
  );
}
