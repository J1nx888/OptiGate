import MenuItem from '@mui/material/MenuItem';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useDeviceQuery } from '@/api/endpoints/devices';
import type { ChildDevice, UserDetail } from '@/api/endpoints/users';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';

import { PhoneAppsCard } from './PhoneAppsCard';
import { WholePhoneCard } from './WholePhoneCard';

const nameOf = (phone: ChildDevice) => phone.label ?? phone.mac_address;

/** The apps on a child's phone and what each may do, then what holds for
 *  the whole phone. */
export function AppsTab({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const phones = data.devices.filter((device) => device.has_app);
  const [chosen, setChosen] = useState<number | null>(null);
  const phone = phones.find(({ id }) => id === chosen) ?? phones[0];
  const name = data.user.display_name;
  if (!phone) {
    return (
      <SectionCard title={t('apps.title', { name, count: 1 })}>
        <Hint>{t('apps.no_phone', { name })}</Hint>
      </SectionCard>
    );
  }
  return (
    <>
      {phones.length > 1 && (
        <TextField
          select
          size="small"
          label={t('apps.phone')}
          value={phone.id}
          onChange={(e) => {
            setChosen(Number(e.target.value));
          }}
          sx={{ mb: 2, minWidth: 220 }}
        >
          {phones.map((each) => (
            <MenuItem key={each.id} value={each.id}>
              {nameOf(each)}
            </MenuItem>
          ))}
        </TextField>
      )}
      <Phone key={phone.id} phone={phone} name={name} count={phones.length} />
    </>
  );
}

function Phone({ phone, name, count }: { phone: ChildDevice; name: string; count: number }) {
  const query = useDeviceQuery(phone.id);
  return (
    <QueryState query={query}>
      {({ away }) => {
        const { apps, limits, bedtime } = away.managed ?? {};
        if (!apps || !limits || !bedtime) return null;
        return (
          <>
            <PhoneAppsCard
              phone={{ id: phone.id, name: nameOf(phone) }}
              name={name}
              phones={count}
              apps={apps}
              limits={limits}
            />
            <WholePhoneCard
              deviceId={phone.id}
              name={name}
              approvals={apps.on}
              limits={limits}
              bedtime={bedtime}
            />
          </>
        );
      }}
    </QueryState>
  );
}
