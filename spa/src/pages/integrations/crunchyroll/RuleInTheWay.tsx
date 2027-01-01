import Alert from '@mui/material/Alert';
import { Trans, useTranslation } from 'react-i18next';

import type { SiteRule } from '@/api/endpoints/integrations';
import { AppLink } from '@/components/AppLink';

/** The parent's own rule decides for this address, so shows aren't checked there. */
export function RuleInTheWay({ rule }: { rule: SiteRule }) {
  const { t } = useTranslation('integrations');
  return (
    <Alert severity="warning">
      <Trans
        t={t}
        i18nKey="crunchyroll.rule_in_the_way"
        values={{ site: rule.pattern_display }}
        components={{ a: <AppLink to={`/domains/${String(rule.id)}`} /> }}
      />
    </Alert>
  );
}
