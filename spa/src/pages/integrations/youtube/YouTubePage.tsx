import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { useYouTubeQuery, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { StatusChip } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ApproveCard } from './ApproveCard';
import { ApprovedTables } from './ApprovedTables';
import { BlockedCard } from './BlockedCard';
import { KeyAndSettingsCard } from './KeyAndSettingsCard';
import { PeopleCard } from './PeopleCard';
import { RequestsCard } from './RequestsCard';
import { SetupCard } from './SetupCard';
import { UnwatchedCard } from './UnwatchedCard';
import { UsageCard } from './UsageCard';

/** Integrations → YouTube (the internal design notes). Optional and
 *  off by default: until it is turned on the page is only the setup card. */
export function YouTubePage() {
  const { t } = useTranslation(['integrations', 'common']);
  const query = useYouTubeQuery();
  const confirm = useConfirm();
  const turnOff = useActionMutation({
    mutationFn: youtubeApi.setEnabled,
    invalidate: [youtubeKeys.view, youtubeKeys.usage],
  });
  return (
    <QueryState query={query}>
      {(data) =>
        data.enabled ? (
          <>
            <SectionCard
              title={t('youtube.title')}
              actions={
                <Button
                  color="error"
                  disabled={turnOff.isPending}
                  onClick={async () => {
                    if (
                      await confirm({
                        title: t('youtube.turn_off.title'),
                        body: t('youtube.turn_off.body', {
                          people: data.people.filter((p) => p.enabled).length,
                        }),
                        points: [
                          t('youtube.turn_off.unblocked'),
                          t('youtube.turn_off.not_signed_out'),
                          t('youtube.turn_off.watch_page'),
                          t('youtube.turn_off.kept'),
                        ],
                        confirmLabel: t('common:confirm.agree'),
                        destructive: true,
                      })
                    ) {
                      turnOff.mutate(false);
                    }
                  }}
                >
                  {t('youtube.turn_off.button')}
                </Button>
              }
            >
              <div>
                <StatusChip tone="allowed" label={t('youtube.on')} />
              </div>
              <Hint>{t('youtube.intro', { url: data.watch_url })}</Hint>
              <Hint>{t('youtube.kids_note')}</Hint>
            </SectionCard>
            <RequestsCard requests={data.requests} />
            <UnwatchedCard items={data.unwatched} />
            <PeopleCard people={data.people} />
            <ApproveCard canApprove={data.api_key_set} />
            <ApprovedTables channels={data.channels} videos={data.videos} />
            <BlockedCard blocked={data.blocked} />
            <UsageCard />
            <KeyAndSettingsCard view={data} />
          </>
        ) : (
          <SetupCard view={data} />
        )
      }
    </QueryState>
  );
}
