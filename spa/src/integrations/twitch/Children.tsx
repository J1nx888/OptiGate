import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';

import { useActionMutation } from '@/hooks/useActionMutation';
import { ListRows } from '@/components/rows/ListRow';
import { useConfirmSwitch } from '@/pages/integrations/curated/useConfirmSwitch';
import { ChildRow } from '@/pages/integrations/layout/ChildRow';
import { ChildrenCard } from '@/pages/integrations/layout/ChildrenCard';
import { MoreSearchesForm } from '@/pages/integrations/layout/MoreSearchesForm';
import { DialogButton } from '@/pages/users/DialogButton';

import { twitchApi, twitchKeys, type TwitchLabel, type TwitchPerson } from './api';
import { LabelsRow } from './LabelsRow';
import { useTwitchText } from './text';

/** The caps the select offers; "No cap" is null. */
const CAPS = [0, 5, 10, 15, 20, 30, 50, 100];
const NO_CAP = 'none';

/** Who Twitch is on for, with the labels they may watch and their
 *  searches. */
export function Children({
  enabled,
  people,
  labels,
}: {
  enabled: boolean;
  people: TwitchPerson[];
  labels: TwitchLabel[];
}) {
  return (
    <ChildrenCard enabled={enabled}>
      {people.map((person) => (
        <Child key={person.id} enabled={enabled} person={person} labels={labels} />
      ))}
    </ChildrenCard>
  );
}

function Child({
  enabled,
  person,
  labels,
}: {
  enabled: boolean;
  person: TwitchPerson;
  labels: TwitchLabel[];
}) {
  const t = useTwitchText();
  const confirmSwitch = useConfirmSwitch(t);
  const save = useActionMutation({
    mutationFn: twitchApi.savePerson,
    invalidate: [twitchKeys.view],
  });
  const update = (patch: Partial<TwitchPerson>) => {
    const next = { ...person, ...patch };
    save.mutate({
      userId: person.id,
      enabled: next.enabled,
      search_enabled: next.search_enabled,
      search_cap: next.search_cap,
    });
  };
  const askSwitch = async (on: boolean) => {
    if (await confirmSwitch(person, on)) update({ enabled: on });
  };
  const { display_name: name, search_cap: cap, searches_today: used } = person;
  const searches = () => {
    if (!person.search_enabled) return t('rows.no_search');
    return cap === null
      ? t('rows.searches_no_cap', { used })
      : t('rows.searches', { count: cap, used });
  };
  return (
    <ChildRow
      person={person}
      text={t}
      enabled={enabled}
      sayReady
      facts={[
        person.labels.length === 0
          ? t('rows.no_labels')
          : t('rows.labels', { allowed: person.labels.length, count: labels.length }),
        searches(),
        person.search_enabled &&
          person.search_bonus_today > 0 &&
          t('rows.extra_today', { count: person.search_bonus_today }),
      ]}
      buttons={person.search_enabled && cap !== null && <MoreToday person={person} perDay={cap} />}
      busy={save.isPending}
      onSwitch={(on) => void askSwitch(on)}
    >
      <ListRows label={t('rows.settings', { name })}>
        <LabelsRow person={person} labels={labels} />
      </ListRows>
      <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
        <FormControlLabel
          label={t('people.search')}
          control={
            <Checkbox
              checked={person.search_enabled}
              disabled={save.isPending}
              slotProps={{ input: { 'aria-label': t('people.search_for', { name }) } }}
              onChange={(e) => {
                update({ search_enabled: e.target.checked });
              }}
            />
          }
        />
        <TextField
          select
          size="small"
          disabled={!person.search_enabled || save.isPending}
          label={t('people.cap')}
          value={cap === null ? NO_CAP : String(cap)}
          sx={{ minWidth: 160 }}
          onChange={(e) => {
            const value = e.target.value;
            update({ search_cap: value === NO_CAP ? null : Number(value) });
          }}
        >
          {capChoices(cap).map((choice) => (
            <MenuItem key={choice} value={String(choice)}>
              {t('people.cap_n', { count: choice })}
            </MenuItem>
          ))}
          <MenuItem value={NO_CAP}>{t('people.no_cap')}</MenuItem>
        </TextField>
      </Stack>
    </ChildRow>
  );
}

/** A cap set elsewhere that the select doesn't list is still offered. */
function capChoices(cap: number | null): number[] {
  return cap === null || CAPS.includes(cap) ? CAPS : [...CAPS, cap].sort((a, b) => a - b);
}

/** Extra searches for one child, for today only. */
function MoreToday({ person, perDay }: { person: TwitchPerson; perDay: number }) {
  const t = useTwitchText();
  const give = useActionMutation({
    mutationFn: twitchApi.addSearchBonus,
    invalidate: [twitchKeys.view],
  });
  return (
    <DialogButton
      label={t('people.more')}
      title={t('people.more_title', { name: person.display_name })}
    >
      {(close) => (
        <MoreSearchesForm
          text={t}
          used={person.searches_today}
          perDay={perDay}
          extraToday={person.search_bonus_today}
          busy={give.isPending}
          onGive={(extra) => {
            give.mutate({ userId: person.id, extra }, { onSuccess: close });
          }}
        />
      )}
    </DialogButton>
  );
}
