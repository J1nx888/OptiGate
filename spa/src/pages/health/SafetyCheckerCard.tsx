import { useTranslation } from 'react-i18next';

import type { HealthView } from '@/api/endpoints/health';
import type { StatusTone } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';

import { BadgeLine } from './BadgeLine';
import { CardTitle } from './CardTitle';
import { CommandLine } from './CommandLine';

type CheckerState = HealthView['safety_checker']['state'];

const TONE: Record<CheckerState, StatusTone> = {
  running: 'allowed',
  stopped: 'blocked',
  left_out: 'neutral',
};

/** Shows why it stopped: from its own log, or from setup starting it again. */
const LOG_COMMAND = 'sudo docker logs --tail 50 optigate-safety-worker';
const SETUP_COMMAND = 'sudo ./setup.sh';

/** Safety scanning's checker, the optional service that judges
 *  conversations and writes down what flagged videos say. */
export function SafetyCheckerCard({ checker }: { checker: HealthView['safety_checker'] }) {
  const { t } = useTranslation('health');
  const { state } = checker;
  return (
    <SectionCard
      title={
        <CardTitle title={t('safety_checker.title')} subtitle={t('safety_checker.subtitle')} />
      }
    >
      <BadgeLine tone={TONE[state]} label={t(`safety_checker.${state}`)} />
      <Hint>{t(`safety_checker.${state}_hint`)}</Hint>
      {state === 'stopped' && <CommandLine command={LOG_COMMAND} />}
      {state !== 'running' && <CommandLine command={SETUP_COMMAND} />}
    </SectionCard>
  );
}
