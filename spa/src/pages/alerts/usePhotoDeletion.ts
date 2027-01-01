import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  awayApi,
  type SafetyFinding,
  type SafetyFindingDetail,
} from '@/api/endpoints/awayFromHome';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useConfirm } from '@/hooks/useConfirm';
import { pushNotice } from '@/stores/noticeStore';

import { useAlertCache } from './useAlertCache';

/** Deleting the open alert's picture, as the picture itself offers it. */
export interface PhotoDeletion {
  ask: () => Promise<void>;
  pending: boolean;
  failed: boolean;
}

/** A video's alert brings its video, unless it was too large and only its flagged frame came. */
const sendsVideo = ({ record }: SafetyFindingDetail) =>
  record.video === true && record.frame_only !== true;

/** As the box has it once its picture is deleted: a new alert counts as reviewed. */
const withoutPhoto = ({ state }: SafetyFinding) => ({
  has_photo: false,
  state: state === 'new' ? 'reviewed' : state,
});

/** Deleting alerts' photos and videos from the box, always asked first. */
export function usePhotoDeletion({
  name,
  onDeleted,
}: {
  name: string;
  onDeleted: (alertIds: number[]) => void;
}) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const confirm = useConfirm();
  const cache = useAlertCache();
  const remove = useMutation({
    mutationFn: async (alerts: SafetyFinding[]) => {
      const notices = [];
      for (const { id, device_id } of alerts) {
        notices.push(
          (await awayApi.deleteSafetyPhoto({ deviceId: device_id, alertId: id })).notice,
        );
        cache.change([id], withoutPhoto);
      }
      return notices;
    },
    onSuccess: (notices, alerts) => {
      // The row may go with its picture, so what happened is said apart from it.
      const [only] = notices;
      if (only && notices.length === 1) pushNotice(only);
      onDeleted(alerts.map(({ id }) => id));
    },
    onSettled: cache.reload,
  });

  /** The question after a mark: the pictures are still here, which the mark alone doesn't say. */
  const askStillHere = async (alerts: SafetyFinding[], question: Parameters<typeof confirm>[0]) => {
    const sure = await confirm(question);
    if (sure) remove.mutate(alerts);
  };

  return {
    ask: async (alert: SafetyFinding, detail: SafetyFindingDetail) => {
      const words = sendsVideo(detail) ? 'video' : 'other';
      const sure = await confirm({
        title: t(`safety.alerts.${words}.delete_title`),
        body: t(`safety.alerts.${words}.delete_body`, { name }),
        confirmLabel: t('safety.alerts.other.delete'),
      });
      if (sure) remove.mutate([alert]);
    },
    /** Asks once, however many pictures the marked alerts have. */
    askAfterMark: async (marked: readonly SafetyFinding[], open: SafetyFindingDetail) => {
      const stillHere = marked.filter(
        (alert) => alert.has_photo && (alert.id !== open.id || open.photo?.state === 'stored'),
      );
      const [only] = stillHere;
      if (!only) return;

      if (stillHere.length === 1 && only.id === open.id && open.photo) {
        const words = sendsVideo(open) ? 'video' : 'other';
        const until = formatTimestamp(open.photo.kept_until, zone);
        await askStillHere(stillHere, {
          title: t(`safety.alerts.${words}.still_here_title`),
          body: t(`safety.alerts.${words}.still_here_body`, { name, until }),
          confirmLabel: t('safety.alerts.other.still_here_delete'),
          cancelLabel: t('safety.alerts.other.still_here_keep'),
        });
        return;
      }
      const count = stillHere.length;
      await askStillHere(stillHere, {
        title: t('safety.alerts.still_here_several.title', { count }),
        body: t('safety.alerts.still_here_several.body', { count, name }),
        confirmLabel: t('safety.alerts.still_here_several.delete', { count }),
        cancelLabel: t('safety.alerts.still_here_several.keep', { count }),
      });
    },
    pending: remove.isPending,
    failed: remove.isError,
  };
}
