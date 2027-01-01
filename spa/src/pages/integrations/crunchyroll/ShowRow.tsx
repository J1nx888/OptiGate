import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import {
  CRUNCHYROLL_INVALIDATE,
  crunchyrollApi,
  type CrunchyrollSeries,
} from '@/api/endpoints/integrations';
import { ItemLink } from '@/components/ItemLink';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ListRow } from '@/components/rows/ListRow';

import { ApprovedRow } from '../layout/ApprovedRow';
import { useNameList } from '../layout/useNameList';

/** One approved show: who it is for, and behind Change taking it from one
 *  child or from everyone. */
export function ShowRow({ show }: { show: CrunchyrollSeries }) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const list = useNameList();
  const removeOne = useActionMutation({
    mutationFn: crunchyrollApi.removeOne,
    invalidate: CRUNCHYROLL_INVALIDATE,
  });
  const removeAll = useActionMutation({
    mutationFn: crunchyrollApi.removeAll,
    invalidate: CRUNCHYROLL_INVALIDATE,
  });
  const { series_id: id, series_name: title, users } = show;

  const askRemoveAll = async () => {
    const agreed = await confirm({
      body: t('crunchyroll.shows.confirm_remove_all', { title, count: users.length }),
      confirmLabel: t('crunchyroll.shows.remove_all'),
      destructive: true,
    });
    if (agreed) removeAll.mutate(id);
  };
  return (
    <ApprovedRow
      title={title}
      link={
        <ItemLink integration="crunchyroll" kind="show" id={id}>
          {title}
        </ItemLink>
      }
      state={sentences([t('page.for', { names: list(users.map((user) => user.name)) })])}
      actions={
        <Button
          size="small"
          color="error"
          disabled={removeAll.isPending}
          aria-label={t('crunchyroll.shows.remove_all_named', { title })}
          onClick={() => void askRemoveAll()}
        >
          {t('crunchyroll.shows.remove_all')}
        </Button>
      }
    >
      {users.map((user) => (
        <ListRow
          key={user.id}
          actions={
            <Button
              size="small"
              color="error"
              disabled={removeOne.isPending}
              aria-label={t('crunchyroll.shows.remove_for', { title, name: user.name })}
              onClick={() => {
                removeOne.mutate({ seriesId: id, userId: user.id });
              }}
            >
              {t('crunchyroll.shows.remove')}
            </Button>
          }
        >
          {user.name}
        </ListRow>
      ))}
    </ApprovedRow>
  );
}
