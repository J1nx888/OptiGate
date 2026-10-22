import Alert from '@mui/material/Alert';
import Typography from '@mui/material/Typography';
import { Trans, useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { userKeys, useUserDetailQuery } from '@/api/endpoints/users';
import { ApiError } from '@/api/errors';
import { ActiveOverrideCard } from '@/components/ActiveOverrideCard';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { GlobalSitesCard } from '@/components/GlobalSitesCard';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ShiftModeForm } from '@/components/ShiftModeForm';
import { useServerText } from '@/i18n/useServerText';

import { UserDevicesCard, UserPauseCard } from './DeviceCards';
import { ActiveNowCard, UserSchedulesCard } from './ScheduleCards';
import { AssignedSitesCard, ChangePasswordCard, ShowsCard } from './SitesAndShowsCards';

/** One kid's page (legacy /users/<id>). */
export function UserDetailPage() {
  const { t } = useTranslation('users');
  const serverText = useServerText();
  const userId = Number(useParams().userId);
  const query = useUserDetailQuery(userId);
  const detailKey = [userKeys.detail(userId)];

  // An unknown or deleted user: say so and link back, instead of the
  // classic flash-redirect to the list (deliberate change D12-1).
  if (query.isError && ApiError.from(query.error).status === 404) {
    return (
      <>
        <BackLink listPath="/users" listLabel={t('back_all')} />
        <Alert severity="warning" action={<AppLink to="/users">{t('back_all')}</AppLink>}>
          {serverText(ApiError.from(query.error))}
        </Alert>
      </>
    );
  }

  return (
    <>
      <BackLink listPath="/users" listLabel={t('back_all')} />
      <QueryState query={query}>
        {(d) => {
          const name = d.user.display_name;
          return (
            <>
              <Typography variant="h5" component="h1" sx={{ mb: 2 }}>
                {name} <code>({d.user.username})</code>
              </Typography>
              <ActiveNowCard name={name} schedules={d.active_schedules} />
              <UserSchedulesCard data={d} />
              {d.active_override ? (
                <ActiveOverrideCard
                  override={d.active_override}
                  name={name}
                  invalidate={detailKey}
                />
              ) : (
                // Always shown: with no schedule to shift to, it says why
                // and where to add one (it used to vanish).
                <SectionCard title={t('shift.title')}>
                  {d.override_schedules.length > 0 ? (
                    <>
                      <Hint>{t('shift.hint', { name })}</Hint>
                      <ShiftModeForm
                        target={`user:${userId}`}
                        schedules={d.override_schedules}
                        invalidate={detailKey}
                      />
                    </>
                  ) : (
                    <Hint>
                      <Trans
                        t={t}
                        i18nKey="shift.none"
                        values={{ name }}
                        components={{ a: <AppLink to="/schedules" /> }}
                      />
                    </Hint>
                  )}
                </SectionCard>
              )}
              <UserPauseCard userId={userId} user={d.user} pause={d.pause} />
              <UserDevicesCard userId={userId} name={name} devices={d.devices} />
              <AssignedSitesCard userId={userId} />
              <GlobalSitesCard domains={d.global_domains} />
              <ShowsCard userId={userId} shows={d.shows} otherShows={d.other_approved_shows} />
              <ChangePasswordCard userId={userId} />
            </>
          );
        }}
      </QueryState>
    </>
  );
}
