import { useMutation, useQueryClient } from '@tanstack/react-query';

import type { ApiError } from '@/api/errors';

import { changeLoadedVideo, type Video, watchActions } from './api';
import { VideoCard } from './VideoCard';

/** A tile for a video the viewer may play: tapping it plays it, and the
 *  star adds it to (or takes it out of) the viewer's own favorites. */
export function PlayableCard({ video, onPlay }: { video: Video; onPlay: (video: Video) => void }) {
  const queryClient = useQueryClient();
  const favorite = useMutation<{ favorite: boolean }, ApiError, boolean>({
    mutationFn: (next) => watchActions.setFavorite(video.video_id, next),
    onSuccess: async (saved) => {
      await changeLoadedVideo(queryClient, video.video_id, (loaded) => ({
        ...loaded,
        favorite: saved.favorite,
      }));
    },
  });
  // Show the new state straight away, while the lists refresh.
  const isFavorite = favorite.isPending ? favorite.variables : video.favorite === true;
  // A stream that hasn't started has nothing to play yet: the tile says when.
  const upcoming = video.live_state === 'upcoming';
  return (
    <VideoCard
      video={{ ...video, favorite: isFavorite }}
      onPlay={
        upcoming
          ? undefined
          : () => {
              onPlay(video);
            }
      }
      onFavorite={
        upcoming
          ? undefined
          : () => {
              favorite.mutate(!isFavorite);
            }
      }
    />
  );
}
