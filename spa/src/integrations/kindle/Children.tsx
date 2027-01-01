import { useActionMutation } from '@/hooks/useActionMutation';
import { ChildRow } from '@/pages/integrations/layout/ChildRow';
import { ChildrenCard } from '@/pages/integrations/layout/ChildrenCard';

import { kindleApi, kindleKeys, type KindlePerson } from './api';
import { useKindleText } from './text';

/** Who Amazon Kindle is on for. */
export function Children({ enabled, people }: { enabled: boolean; people: KindlePerson[] }) {
  const t = useKindleText();
  const save = useActionMutation({
    mutationFn: kindleApi.savePerson,
    invalidate: [kindleKeys.view],
  });
  return (
    <ChildrenCard enabled={enabled}>
      {people.map((person) => (
        <ChildRow
          key={person.id}
          person={person}
          text={t}
          enabled={enabled}
          facts={[t('people.approved_count', { count: person.approved_books })]}
          busy={save.isPending}
          onSwitch={(on) => {
            save.mutate({ userId: person.id, enabled: on });
          }}
        />
      ))}
    </ChildrenCard>
  );
}
