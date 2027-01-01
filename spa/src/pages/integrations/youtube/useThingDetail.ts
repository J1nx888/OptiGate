import { useTranslation } from 'react-i18next';

/** What a channel or video is, and whose: "Video from Nature Lab". */
export function useThingDetail() {
  const { t } = useTranslation('integrations');
  return ({ kind, channel_title }: { kind: 'video' | 'channel'; channel_title: string | null }) =>
    kind === 'video' && channel_title
      ? t('youtube.rows.video_from', { channel: channel_title })
      : t(`youtube.requests.kind.${kind}`);
}
