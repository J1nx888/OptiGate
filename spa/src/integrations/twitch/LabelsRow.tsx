import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';

import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { twitchApi, twitchKeys, type TwitchLabel, type TwitchPerson } from './api';
import { labelNames } from './labels';
import { LabelTicks } from './LabelTicks';
import { useTwitchText } from './text';

interface LabelsProps {
  person: TwitchPerson;
  labels: TwitchLabel[];
}

/** The labels a child may watch, on any channel. */
export function LabelsRow({ person, labels }: LabelsProps) {
  const t = useTwitchText();
  return (
    <ChangeRow
      title={t('people.labels')}
      what={t('people.change_labels_for', { name: person.display_name })}
      state={
        person.labels.length === 0 ? t('people.labels_none') : labelNames(person.labels, labels)
      }
    >
      <LabelsForm person={person} labels={labels} />
    </ChangeRow>
  );
}

/** Starts from the saved labels each time the row is opened, or they change. */
function LabelsForm({ person, labels }: LabelsProps) {
  const t = useTwitchText();
  const save = useActionMutation({
    mutationFn: twitchApi.setPersonLabels,
    invalidate: [twitchKeys.view],
  });
  const [allowed, setAllowed] = useStateWhile<ReadonlySet<string>>(
    person.labels.join(),
    new Set(person.labels),
  );
  return (
    <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
      <Hint>{t('people.labels_body', { name: person.display_name })}</Hint>
      <LabelTicks labels={labels} ticked={allowed} onChange={setAllowed} />
      <Button
        variant="contained"
        size="small"
        disabled={save.isPending}
        onClick={() => {
          save.mutate({
            userId: person.id,
            labels: labels.map((label) => label.id).filter((id) => allowed.has(id)),
          });
        }}
      >
        {t('people.save')}
      </Button>
    </Stack>
  );
}
