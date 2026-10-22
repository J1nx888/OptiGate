import Button from '@mui/material/Button';
import type { QueryKey } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';

import { overridesApi } from '@/api/endpoints/overrides';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';

import { Hint, SectionCard } from './SectionCard';

interface Props {
  override: { id: number; schedule_name: string; expires_at: string };
  /** Whose page this is ("Alex", a group name). */
  name: string;
  invalidate: QueryKey[];
}

/** The "Active override" card of the user and group pages. */
export function ActiveOverrideCard({ override, name, invalidate }: Props) {
  const { t } = useTranslation('schedules');
  const zone = useHouseholdZone();
  const cancel = useActionMutation({ mutationFn: overridesApi.cancel, invalidate });
  return (
    <SectionCard title={t('override.title')}>
      <Hint>
        <Trans
          t={t}
          i18nKey="override.body"
          values={{
            schedule: override.schedule_name,
            until: formatTimestamp(override.expires_at, zone),
            name,
          }}
          components={{ strong: <strong /> }}
        />
      </Hint>
      <div>
        <Button
          size="small"
          color="error"
          variant="outlined"
          disabled={cancel.isPending}
          onClick={() => {
            cancel.mutate(override.id);
          }}
        >
          {t('override.cancel')}
        </Button>
      </div>
    </SectionCard>
  );
}
