import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { SiteAnswer, SiteCheck } from '@/api/endpoints/siteCheck';
import { Hint } from '@/components/SectionCard';

import { rulePath } from './rulePath';
import { useAllowFor } from './useAllowFor';
import { useAnswerWords } from './useAnswerWords';

/** The answer for a person's devices: one when they agree, else one each. */
export function CheckAnswers({ check }: { check: SiteCheck }) {
  const { t } = useTranslation('rules');
  const { answers, person } = check;
  if (answers.length === 0) {
    return <Hint>{t('check.no_devices', { name: person.name })}</Hint>;
  }
  return (
    <Stack component="section" aria-label={t('check.answer')} spacing={2}>
      {answers.map((answer) => (
        <Answer
          key={answer.devices.join()}
          check={check}
          answer={answer}
          named={answers.length > 1}
        />
      ))}
    </Stack>
  );
}

/** Whether it opens, why, and what can be done about it. `named` says which
 *  devices it is about. */
function Answer({
  check,
  answer,
  named,
}: {
  check: SiteCheck;
  answer: SiteAnswer;
  named: boolean;
}) {
  const { t } = useTranslation('rules');
  const words = useAnswerWords()(check, answer);
  const allow = useAllowFor(check);
  const { allow: offer, rule } = answer;
  return (
    <div>
      {named && <Hint>{answer.devices.join(', ')}</Hint>}
      {words.unsure && (
        <Alert severity="warning" sx={{ mb: 1 }}>
          {words.unsure}
        </Alert>
      )}
      <Stack
        direction="row"
        useFlexGap
        spacing={1}
        sx={{ flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}
      >
        <div>
          <Typography sx={{ fontWeight: 600 }}>{words.short}</Typography>
          <Hint>{words.why}</Hint>
          {offer?.how === 'group' && <Hint>{t('check.in_group', { site: offer.site })}</Hint>}
        </div>
        <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: 'wrap' }}>
          {offer?.how === 'group' && (
            <Go to={`/allowlist-groups/${String(offer.id)}`}>{t('check.open_group')}</Go>
          )}
          {offer && offer.how !== 'group' && (
            <Button
              size="small"
              variant="outlined"
              disabled={allow.isPending}
              onClick={() => {
                allow.start(offer);
              }}
            >
              {t('check.allow', { name: check.person.name })}
            </Button>
          )}
          {rule && <Go to={rulePath(rule)}>{t('check.open_rule')}</Go>}
        </Stack>
      </Stack>
    </div>
  );
}

function Go({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Button size="small" variant="outlined" component={RouterLink} to={to}>
      {children}
    </Button>
  );
}
