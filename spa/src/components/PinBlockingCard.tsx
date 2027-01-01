import FormControlLabel from '@mui/material/FormControlLabel';
import Switch from '@mui/material/Switch';
import { Trans, useTranslation } from 'react-i18next';

import type { NoticeResponse } from '@/api/types';
import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { healthPath } from '@/pages/system/sections';

/** DNS-pinned connections' blocking switch (internal #134 phase 2), on a device's
 *  page and on a person's: refuse web connections to addresses OptiGate's
 *  DNS never gave, instead of only recording them. */
export function PinBlockingCard({
  on,
  checking,
  save,
  invalidate,
  person,
  coveredBy = null,
  bump = false,
}: {
  on: boolean;
  checking: boolean;
  save: (enforce: boolean) => Promise<NoticeResponse>;
  invalidate: readonly (readonly unknown[])[];
  /** A person's page: their name. Else a device's page. */
  person?: string;
  /** A device's page: the person whose switch covers it, if it's on. */
  coveredBy?: string | null;
  /** A device's page: it uses SSL-Bump, whose HTTPS this doesn't cover. */
  bump?: boolean;
}) {
  const { t } = useTranslation('common');
  const toggle = useActionMutation({ mutationFn: save, invalidate: [...invalidate] });
  const allowList = { a: <AppLink to="/domains/advanced" /> };
  return (
    <SectionCard title={t('dns_pin_block.title')} id="dnsPinBlocking">
      <Hint>
        {person !== undefined ? (
          <Trans
            t={t}
            i18nKey="dns_pin_block.hint_user"
            values={{ name: person }}
            components={allowList}
          />
        ) : (
          <Trans t={t} i18nKey="dns_pin_block.hint_device" components={allowList} />
        )}
      </Hint>
      <FormControlLabel
        control={
          <Switch
            checked={on}
            disabled={toggle.isPending}
            onChange={(_, checked) => {
              toggle.mutate(checked);
            }}
          />
        }
        label={t('dns_pin_block.label')}
      />
      {coveredBy && <Hint>{t('dns_pin_block.by_person', { name: coveredBy })}</Hint>}
      {bump && (on || coveredBy) && <Hint>{t('dns_pin_block.bump')}</Hint>}
      {!checking && (
        <Hint>
          <Trans
            t={t}
            i18nKey="dns_pin_block.not_checking"
            components={{ a: <AppLink to={healthPath('dns-pinning')} /> }}
          />
        </Hint>
      )}
    </SectionCard>
  );
}
