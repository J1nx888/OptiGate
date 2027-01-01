import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import { type YouTubePerson, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { useActionMutation } from '@/hooks/useActionMutation';
import { DialogButton } from '@/pages/users/DialogButton';

import { useConfirmSwitch } from '../curated/useConfirmSwitch';
import { ChildRow } from '../layout/ChildRow';
import { ChildrenCard } from '../layout/ChildrenCard';
import { MoreSearchesForm } from '../layout/MoreSearchesForm';
import { useYouTubeText } from './text';

/** The server's limit on searches a day. */
const MAX_PER_DAY = 100;

/** Who YouTube is on for, with their Shorts and searches. */
export function Children({ enabled, people }: { enabled: boolean; people: YouTubePerson[] }) {
  return (
    <ChildrenCard enabled={enabled}>
      {people.map((person) => (
        <Child key={person.id} enabled={enabled} person={person} />
      ))}
    </ChildrenCard>
  );
}

function Child({ enabled, person }: { enabled: boolean; person: YouTubePerson }) {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const confirmSwitch = useConfirmSwitch(text);
  const save = useActionMutation({
    mutationFn: youtubeApi.savePerson,
    invalidate: [youtubeKeys.view],
  });
  const update = (patch: Partial<YouTubePerson>) => {
    const next = { ...person, ...patch };
    save.mutate({
      userId: person.id,
      enabled: next.enabled,
      include_shorts: next.include_shorts,
      search_enabled: next.search_enabled,
      search_daily_limit: next.search_daily_limit,
    });
  };
  const askSwitch = async (on: boolean) => {
    if (await confirmSwitch(person, on)) update({ enabled: on });
  };
  const name = person.display_name;
  return (
    <ChildRow
      person={person}
      text={text}
      enabled={enabled}
      facts={[
        t(person.include_shorts ? 'youtube.rows.shorts' : 'youtube.rows.no_shorts'),
        person.search_enabled
          ? t('youtube.rows.searches', {
              count: person.search_daily_limit,
              used: person.searches_today,
            })
          : t('youtube.rows.no_search'),
        person.search_enabled &&
          person.search_bonus_today > 0 &&
          t('youtube.rows.extra_today', { count: person.search_bonus_today }),
      ]}
      buttons={person.search_enabled && <MoreToday person={person} />}
      busy={save.isPending}
      onSwitch={(on) => void askSwitch(on)}
    >
      <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
        <FormControlLabel
          label={t('youtube.people.shorts')}
          control={
            <Checkbox
              checked={person.include_shorts}
              disabled={save.isPending}
              slotProps={{ input: { 'aria-label': t('youtube.people.shorts_for', { name }) } }}
              onChange={(e) => {
                update({ include_shorts: e.target.checked });
              }}
            />
          }
        />
        <FormControlLabel
          label={t('youtube.people.search')}
          control={
            <Checkbox
              checked={person.search_enabled}
              disabled={save.isPending}
              slotProps={{ input: { 'aria-label': t('youtube.people.search_for', { name }) } }}
              onChange={(e) => {
                update({ search_enabled: e.target.checked });
              }}
            />
          }
        />
        <TextField
          // Starts over when the saved number changes, here or elsewhere.
          key={person.search_daily_limit}
          type="number"
          size="small"
          disabled={!person.search_enabled || save.isPending}
          label={t('youtube.people.per_day')}
          defaultValue={person.search_daily_limit}
          slotProps={{ htmlInput: { min: 0, max: MAX_PER_DAY } }}
          sx={{ width: 160 }}
          onBlur={(e) => {
            // Number('') is 0: a cleared field put back what is saved,
            // instead of saving 0 searches a day (internal #463).
            const typed = e.target.value.trim();
            const value = Number(typed);
            if (typed === '' || !Number.isInteger(value)) {
              e.target.value = String(person.search_daily_limit);
              return;
            }
            if (value !== person.search_daily_limit) update({ search_daily_limit: value });
          }}
        />
      </Stack>
    </ChildRow>
  );
}

/** Extra searches for one child, for today only. */
function MoreToday({ person }: { person: YouTubePerson }) {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const give = useActionMutation({
    mutationFn: youtubeApi.addSearchBonus,
    invalidate: [youtubeKeys.view],
  });
  return (
    <DialogButton
      label={t('youtube.people.more')}
      title={t('youtube.people.more_title', { name: person.display_name })}
    >
      {(close) => (
        <MoreSearchesForm
          text={text}
          used={person.searches_today}
          perDay={person.search_daily_limit}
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
