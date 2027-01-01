import { useTranslation } from 'react-i18next';

import { deviceKeys } from '@/api/endpoints/devices';
import { type UserDetail, userKeys, usersApi } from '@/api/endpoints/users';
import { PinBlockingCard } from '@/components/PinBlockingCard';
import { SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';

import { ChangePassword } from './ChangePassword';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { DeleteRow } from '@/components/rows/DeleteRow';
import { KidsAlertsRow } from './KidsAlertsRow';
import { useDeleteChild } from './useDeleteChild';

/** How a child signs in, what applies on all their devices, and deleting
 *  them. */
export function AccountTab({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const { id, display_name: name, username } = data.user;
  const { dns_pin_enforce: refusing, dns_pinning_checking: checking } = data;
  const pinState = () => {
    if (!refusing) return t('account.pin_off');
    return checking ? t('account.pin_on') : t('account.pin_not_checking');
  };
  return (
    <SectionCard title={t('account.title')}>
      <ListRows label={t('account.title')}>
        <ChangeRow title={t('form.sign_in_name')} state={username} action={t('password.title')}>
          <ChangePassword userId={id} />
        </ChangeRow>
        <KidsAlertsRow userId={id} name={name} />
        <ChangeRow title={t('account.pin_title')} state={pinState()}>
          <PinBlockingCard
            person={name}
            on={refusing}
            checking={checking}
            save={(enforce) => usersApi.setDnsPinning({ id, enforce })}
            invalidate={[userKeys.detail(id), deviceKeys.all]}
          />
        </ChangeRow>
        <DeleteRow deletion={useDeleteChild(data)} />
      </ListRows>
    </SectionCard>
  );
}
