import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type SafetyCategory,
  type SafetyHandling,
} from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

const HANDLINGS: SafetyHandling[] = ['push', 'list', 'off'];

/** What a phone that doesn't read words yet can raise. */
const FROM_PICTURES = ['nudity', 'weapons', 'drugs'];

/** The word list has nothing for it yet: a choice about it would promise a check there isn't. */
const NOT_CHECKED = 'grooming';

/** The box refuses it: possible sexual content in a picture is never off. */
const NEVER_OFF = 'nudity';

/** Which of a phone's safety alerts push, are only listed, or aren't raised
 *  (internal #534 step 3; owner, 2026-11-30). Changed at home only. */
export function SafetyCategories({
  deviceId,
  categories,
  readsWords,
  remote,
}: {
  deviceId: number;
  categories: SafetyCategory[];
  readsWords: boolean;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const set = useActionMutation({
    mutationFn: awayApi.setSafetyCategory,
    invalidate: AWAY_INVALIDATE,
  });
  const shown = categories.filter(
    ({ category }) => category !== NOT_CHECKED && (readsWords || FROM_PICTURES.includes(category)),
  );

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2" component="h4">
        {t('safety.categories.title')}
      </Typography>
      <Hint>{t('safety.categories.hint')}</Hint>
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1.5 }}>
        {shown.map(({ category, handling }) => (
          <TextField
            key={category}
            select
            size="small"
            label={t(`safety.categories.name.${category}`, { defaultValue: category })}
            value={handling}
            disabled={remote || set.isPending}
            onChange={(event) => {
              set.mutate({ deviceId, category, handling: event.target.value as SafetyHandling });
            }}
            sx={{ minWidth: 200 }}
          >
            {HANDLINGS.filter((choice) => choice !== 'off' || category !== NEVER_OFF).map(
              (choice) => (
                <MenuItem key={choice} value={choice}>
                  {t(`safety.categories.handling.${choice}`)}
                </MenuItem>
              ),
            )}
          </TextField>
        ))}
      </Stack>
    </Stack>
  );
}
