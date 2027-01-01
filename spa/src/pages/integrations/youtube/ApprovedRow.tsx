import Button from '@mui/material/Button';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import type { AccessSelection } from '@/api/types';
import { ItemLink } from '@/components/ItemLink';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ApprovedRow as SharedApprovedRow } from '../layout/ApprovedRow';
import { WhoRow } from '../layout/WhoRow';

/** The API's name for each kind of approved thing. */
const LISTS = { channel: 'channels', video: 'videos' } as const;

/** One approved channel or video: how it is, and behind Change who it is
 *  for, its own settings, and taking it away. */
export function ApprovedRow({
  kind,
  id,
  title,
  access,
  state,
  tick,
  children,
}: {
  kind: keyof typeof LISTS;
  id: string;
  title: string;
  access: AccessSelection;
  state: string;
  tick: ReactNode;
  /** Its own settings' rows. */
  children?: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const invalidate = [youtubeKeys.view];
  const setAccess = useActionMutation({ mutationFn: youtubeApi.setAccess, invalidate });
  const remove = useActionMutation({ mutationFn: youtubeApi.remove, invalidate });
  const block = useActionMutation({ mutationFn: youtubeApi.block, invalidate });
  const list = LISTS[kind];

  const askRemove = async () => {
    const agreed = await confirm({
      body: t('youtube.approved.confirm_remove', { title }),
      confirmLabel: t('youtube.approved.remove'),
    });
    if (agreed) remove.mutate({ kind: list, id });
  };
  const askBlock = async () => {
    const agreed = await confirm({
      body: t('youtube.approved.confirm_block', { title }),
      confirmLabel: t('youtube.approved.block'),
      destructive: true,
    });
    if (agreed) block.mutate({ kind, target: id });
  };
  return (
    <SharedApprovedRow
      title={title}
      link={
        <ItemLink integration="youtube" kind={kind} id={id}>
          {title}
        </ItemLink>
      }
      state={state}
      tick={tick}
      actions={
        <>
          <Button
            size="small"
            color="error"
            disabled={remove.isPending}
            aria-label={t('youtube.rows.remove_named', { title })}
            onClick={() => void askRemove()}
          >
            {t('youtube.approved.remove')}
          </Button>
          <Button
            size="small"
            color="error"
            disabled={block.isPending}
            aria-label={t('youtube.rows.block_named', { title })}
            onClick={() => void askBlock()}
          >
            {t('youtube.approved.block')}
          </Button>
        </>
      }
    >
      <WhoRow
        title={title}
        access={access}
        busy={setAccess.isPending}
        onSave={(next) => {
          setAccess.mutate({ kind: list, id, access: next });
        }}
      />
      {children}
    </SharedApprovedRow>
  );
}
