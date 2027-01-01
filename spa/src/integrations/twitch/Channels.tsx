import { AppLink } from '@/components/AppLink';
import { ApprovedCard } from '@/pages/integrations/layout/ApprovedCard';

import type { TwitchView } from './api';
import { ChannelRow } from './ChannelRow';
import { useTwitchText } from './text';

/** The approved channels, and the way to every past broadcast that isn't
 *  approved yet. */
export function Channels({ view }: { view: TwitchView }) {
  const t = useTwitchText();
  return (
    <ApprovedCard
      things={view.channels.map((channel) => ({
        key: channel.channel_id,
        title: channel.display_name,
        words: `${channel.display_name} ${channel.login}`,
        channel,
      }))}
      links={<AppLink to="/integrations/twitch/broadcasts">{t('broadcasts.waiting_link')}</AppLink>}
      row={({ channel }) => (
        <ChannelRow channel={channel} labels={view.labels} people={view.people} />
      )}
    />
  );
}
