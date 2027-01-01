import { useTranslation } from 'react-i18next';

import {
  CRUNCHYROLL_INVALIDATE,
  crunchyrollApi,
  type CrunchyrollPerson,
} from '@/api/endpoints/integrations';
import { AppLink } from '@/components/AppLink';
import { useActionMutation } from '@/hooks/useActionMutation';

import { ChildRow } from '../layout/ChildRow';
import { ChildrenCard } from '../layout/ChildrenCard';
import { useCrunchyrollText } from './text';
import { useConfirmPerson } from './useConfirmPerson';

/** Who Crunchyroll is on for, with how many shows each may watch. */
export function Children({ enabled, people }: { enabled: boolean; people: CrunchyrollPerson[] }) {
  return (
    <ChildrenCard enabled={enabled}>
      {people.map((person) => (
        <Child key={person.id} enabled={enabled} person={person} />
      ))}
    </ChildrenCard>
  );
}

function Child({ enabled, person }: { enabled: boolean; person: CrunchyrollPerson }) {
  const { t } = useTranslation('integrations');
  const text = useCrunchyrollText();
  const confirmPerson = useConfirmPerson();
  const save = useActionMutation({
    mutationFn: crunchyrollApi.setPerson,
    invalidate: CRUNCHYROLL_INVALIDATE,
  });
  const askSwitch = async (on: boolean) => {
    if (await confirmPerson(person, on)) save.mutate({ userId: person.id, enabled: on });
  };
  return (
    <ChildRow
      person={person}
      text={text}
      enabled={enabled}
      sayReady
      facts={[
        person.shows > 0
          ? t('crunchyroll.children.shows', { count: person.shows })
          : t('crunchyroll.children.no_shows'),
      ]}
      busy={save.isPending}
      onSwitch={(on) => void askSwitch(on)}
    >
      <AppLink to={`/users/${String(person.id)}?tab=sites`}>
        {t('crunchyroll.children.open_shows', { name: person.display_name })}
      </AppLink>
    </ChildRow>
  );
}
