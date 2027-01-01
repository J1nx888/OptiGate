import Button from '@mui/material/Button';
import List from '@mui/material/List';
import ListItem from '@mui/material/ListItem';
import ListItemText from '@mui/material/ListItemText';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type TimeAnswer, UNLIMITED } from '@/api/endpoints/awayFromHome';
import { formatTimeIn } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Today's answered requests for more time and the time a parent added
 *  unasked (internal #456), so a grant doesn't vanish from the page. Time
 *  added can be taken back, and no limit today ended (internal #483). */
export function TodaysAnswers({ deviceId, answers }: { deviceId: number; answers: TimeAnswer[] }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const confirm = useConfirm();
  const takeBack = useActionMutation({
    mutationFn: awayApi.takeBackTime,
    invalidate: AWAY_INVALIDATE,
  });
  if (answers.length === 0) return null;

  const result = (answer: TimeAnswer) => {
    if (answer.minutes === null) return t('limits.answer_no');
    if (answer.minutes >= UNLIMITED) return t('limits.answer_unlimited');
    return t('limits.answer_minutes', { minutes: answer.minutes });
  };
  const text = (answer: TimeAnswer) => {
    const key = answer.asked
      ? 'limits.answer_asked'
      : answer.on_phone
        ? 'limits.answer_on_phone'
        : 'limits.answer_unasked';
    const line = t(key, {
      what: answer.label ?? t('limits.whole_phone_name'),
      result: result(answer),
      at: formatTimeIn(DateTime.fromISO(answer.at, { zone: 'utc' }).setZone(zone)),
    });
    return answer.taken_back ? t('limits.answer_taken_back', { answer: line }) : line;
  };
  const askTakeBack = async (answer: TimeAnswer, extraId: number) => {
    const unlimited = (answer.minutes ?? 0) >= UNLIMITED;
    const ok = await confirm({
      title: unlimited
        ? t('limits.take_back_confirm.title_unlimited')
        : t('limits.take_back_confirm.title', { minutes: answer.minutes }),
      body: t('limits.take_back_confirm.body'),
      confirmLabel: t(unlimited ? 'limits.end_unlimited' : 'limits.take_back'),
    });
    if (ok) takeBack.mutate({ deviceId, extraId });
  };

  return (
    <Stack spacing={0.5}>
      <Typography variant="subtitle2" component="h4">
        {t('limits.answers_title')}
      </Typography>
      <List dense disablePadding aria-label={t('limits.answers_title')}>
        {answers.map((answer) => {
          const extraId = answer.extra_id;
          const canTakeBack = extraId !== null && !answer.taken_back;
          const action = t(
            (answer.minutes ?? 0) >= UNLIMITED ? 'limits.end_unlimited' : 'limits.take_back',
          );
          return (
            <ListItem
              key={`${answer.at}-${answer.package ?? ''}-${String(extraId)}`}
              disableGutters
              secondaryAction={
                canTakeBack && (
                  <Button
                    size="small"
                    disabled={takeBack.isPending}
                    aria-label={t('limits.take_back_aria', { action, answer: text(answer) })}
                    onClick={() => void askTakeBack(answer, extraId)}
                  >
                    {action}
                  </Button>
                )
              }
            >
              <ListItemText primary={text(answer)} sx={{ pr: canTakeBack ? 14 : 0 }} />
            </ListItem>
          );
        })}
      </List>
    </Stack>
  );
}
