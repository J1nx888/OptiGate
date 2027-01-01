import Button from '@mui/material/Button';
import { Link as RouterLink } from 'react-router';

import { useActionMutation } from '@/hooks/useActionMutation';
import { ListRow } from '@/components/rows/ListRow';
import { SetupCard } from '@/pages/integrations/layout/SetupCard';
import { useConfirmIntegration } from '@/pages/integrations/layout/useConfirmIntegration';

import { kindleApi, kindleKeys, type KindleView } from './api';
import { useKindleText } from './text';

/** How to set it up, and the integration's own switch: Amazon needs no
 *  account or key here. */
export function Setup({ view }: { view: KindleView }) {
  const t = useKindleText();
  const confirmSwitch = useConfirmIntegration(t);
  const setEnabled = useActionMutation({
    mutationFn: kindleApi.setEnabled,
    invalidate: [kindleKeys.view],
  });
  const people = view.people.filter((person) => person.enabled).length;
  const askSwitch = async () => {
    if (await confirmSwitch(!view.enabled, people)) setEnabled.mutate(!view.enabled);
  };
  return (
    <SetupCard
      text={t}
      enabled={view.enabled}
      approved={view.books.length}
      busy={setEnabled.isPending}
      onSwitch={() => void askSwitch()}
      effects={[
        t('setup.effect_books'),
        t('setup.effect_library'),
        t('setup.effect_app'),
        t('setup.effect_unchecked'),
        t('setup.effect_countries'),
        t('setup.effect_others'),
      ]}
    >
      <ListRow
        hint={t('setup.steps')}
        actions={
          <Button
            component={RouterLink}
            to="/integrations/kindle/setup"
            size="small"
            variant="outlined"
            aria-label={t('setup_help.title')}
          >
            {t('setup.read')}
          </Button>
        }
      >
        {t('setup.how')}
      </ListRow>
    </SetupCard>
  );
}
