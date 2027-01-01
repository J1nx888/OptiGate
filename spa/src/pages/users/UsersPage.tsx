import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { visuallyHidden } from '@mui/utils';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type ListedChild, useChildrenQuery } from '@/api/endpoints/users';
import { AddToggle } from '@/components/AddToggle';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';

import { AddChildForm } from './AddChildForm';
import { ChildRows } from './ChildRows';
import { MoreAboutChildren } from './MoreAboutChildren';
import { PauseEveryone } from './PauseEveryone';

/** The children, what is on for each now, and adding one (internal #771). */
export function UsersPage() {
  const { t } = useTranslation('nav');
  const query = useChildrenQuery();
  return (
    <>
      {/* The top bar shows it. */}
      <Typography component="h1" sx={visuallyHidden}>
        {t('users')}
      </Typography>
      <QueryState query={query}>{(people) => <Children people={people} />}</QueryState>
    </>
  );
}

function Children({ people }: { people: ListedChild[] }) {
  const { t } = useTranslation('users');
  const empty = people.length === 0;
  // Null until a parent opens or closes the form: open while there is no one.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const adding = chosen ?? empty;
  return (
    <>
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, mb: 2 }}>
        {!empty && <PauseEveryone people={people} />}
        <AddToggle label={t('add.title')} adding={adding} onChange={setChosen} />
      </Stack>
      {adding && (
        <SectionCard title={t('add.title')}>
          <AddChildForm
            onAdded={() => {
              setChosen(false);
            }}
          />
        </SectionCard>
      )}
      <Card sx={{ mb: 2 }}>
        <CardContent sx={{ '&:last-child': { pb: 2 } }}>
          {empty ? <Hint>{t('list.empty')}</Hint> : <ChildRows people={people} />}
        </CardContent>
      </Card>
      <MoreAboutChildren />
    </>
  );
}
