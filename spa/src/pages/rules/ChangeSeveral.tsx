import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import Stack from '@mui/material/Stack';
import type { QueryKey } from '@tanstack/react-query';
import { type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { AccessSelection, NoticeResponse } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { BulkToolbar } from '@/components/BulkToolbar';
import { BusyButton } from '@/components/BusyButton';
import { DownloadButton } from '@/components/DownloadButton';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** What a tab's rules can have done to several of them at once. */
export interface SeveralActions {
  /** The rules allow something, or block it (AccessSelector's words). */
  variant: 'allow' | 'block';
  /** The whole list as a CSV, a path under /api/v1. */
  downloadHref: string;
  remove: (ids: number[]) => Promise<NoticeResponse>;
  setAccess: (change: { ids: number[]; access: AccessSelection }) => Promise<NoticeResponse>;
  invalidate: QueryKey[];
  /** One more button of the tab's own. */
  extra?: (ids: number[]) => ReactNode;
}

/** The bar over a list while a parent changes several of its rules. */
export function ChangeSeveral({
  ids,
  onClear,
  actions,
}: {
  ids: number[];
  onClear: () => void;
  actions: SeveralActions;
}) {
  const { t } = useTranslation(['rules', 'common']);
  const confirm = useConfirm();
  const [choosingWho, setChoosingWho] = useState(false);
  const [access, setAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const none = ids.length === 0;
  // Nothing ticked, nobody to choose for.
  const showWho = choosingWho && !none;
  const { invalidate } = actions;
  const remove = useActionMutation({
    mutationFn: actions.remove,
    invalidate,
    onSuccess: onClear,
  });
  const apply = useActionMutation({
    mutationFn: actions.setAccess,
    invalidate,
    onSuccess: onClear,
  });

  return (
    <>
      <BulkToolbar
        leading={<DownloadButton href={actions.downloadHref} label={t('several.download')} />}
        countText={none ? t('several.none') : t('several.count', { count: ids.length })}
      >
        {actions.extra?.(ids)}
        <Button
          size="small"
          disabled={none}
          aria-expanded={showWho}
          onClick={() => {
            setChoosingWho(!showWho);
          }}
        >
          {t('several.who')}
        </Button>
        <BusyButton
          size="small"
          color="error"
          disabled={none}
          busy={remove.isPending}
          busyLabel={t('several.deleting')}
          onClick={async () => {
            const ok = await confirm({
              body: t('several.confirm_delete', { count: ids.length }),
              confirmLabel: t('common:actions.delete'),
            });
            if (ok) remove.mutate(ids);
          }}
        >
          {t('common:actions.delete')}
        </BusyButton>
      </BulkToolbar>
      <Collapse in={showWho} unmountOnExit>
        <Stack spacing={1.5} sx={{ mb: 1 }}>
          <Hint>{t('several.who_hint')}</Hint>
          <AccessSelector variant={actions.variant} value={access} onChange={setAccess} />
          <div>
            <Button
              variant="contained"
              size="small"
              disabled={apply.isPending}
              onClick={() => {
                apply.mutate({ ids, access });
              }}
            >
              {t('several.apply', { count: ids.length })}
            </Button>
          </div>
        </Stack>
      </Collapse>
    </>
  );
}
