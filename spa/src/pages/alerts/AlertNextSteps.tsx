import Box from '@mui/material/Box';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { SafetyFindingDetail } from '@/api/endpoints/awayFromHome';

const SELF_HARM = 'self_harm';
const SELF_HARM_STEPS = ['ask', 'now', 'lifeline', 'text_line', 'safe', 'calm'] as const;
const SEXUAL_PICTURE_STEPS = ['copy', 'talk', 'adult', 'report', 'police'] as const;
const PLANS = [
  'grooming',
  'sexual_talk',
  'bullying',
  'violence',
  'weapons',
  'drugs',
  'profanity',
] as const;

/** What a parent could do about an alert (internal #771; wording approved by the
 *  owner, 2026-12-22). Self-harm's are there whenever it is among what the
 *  alert was flagged for. */
export function AlertNextSteps({ alert, name }: { alert: SafetyFindingDetail; name: string }) {
  const { t } = useTranslation('away');
  const flagged = [alert.category, ...(alert.record.categories ?? []), ...(alert.heard ?? [])];
  const plan =
    alert.kind === 'other_flag' ? PLANS.find((category) => category === alert.category) : undefined;
  const steps = (of: (typeof PLANS)[number] | 'deleted') =>
    t(`safety.alerts.steps.${of}`, { name, returnObjects: true });

  return (
    <>
      {flagged.includes(SELF_HARM) && (
        <Steps
          list="ul"
          title={t('safety.alerts.self_harm.title')}
          text={t('safety.alerts.self_harm.text')}
          steps={SELF_HARM_STEPS.map((step) => t(`safety.alerts.self_harm.step.${step}`, { name }))}
        />
      )}
      {alert.kind === 'sexual_path' && (
        <Steps
          title={t('safety.alerts.sexual.next_steps')}
          steps={SEXUAL_PICTURE_STEPS.map((step) =>
            t(`safety.alerts.sexual.step.${step}`, { name }),
          )}
        />
      )}
      {plan && <Steps title={t('safety.alerts.steps.title')} steps={steps(plan)} />}
      {plan === 'sexual_talk' && (
        <Steps title={t('safety.alerts.steps.grooming_title')} steps={steps('grooming')} />
      )}
      {alert.kind === 'deleted_unscanned' && (
        <Steps title={t('safety.alerts.steps.title')} steps={steps('deleted')} />
      )}
    </>
  );
}

function Steps({
  title,
  text,
  steps,
  list = 'ol',
}: {
  title: string;
  text?: string;
  steps: readonly string[];
  list?: 'ol' | 'ul';
}) {
  return (
    <Box>
      <Typography variant="subtitle2" component="h4">
        {title}
      </Typography>
      {text && <Typography variant="body2">{text}</Typography>}
      <Box component={list} sx={{ m: 0, pl: 2.5 }}>
        {steps.map((step) => (
          <Typography component="li" variant="body2" key={step} sx={{ mb: 0.5 }}>
            {step}
          </Typography>
        ))}
      </Box>
    </Box>
  );
}
