import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { renderWatch } from '@/test/renderWatch';

import { VirtualVideoGrid } from './VirtualVideoGrid';

const videos = (count: number) =>
  Array.from({ length: count }, (_unused, n) => ({ video_id: `video-${String(n)}` }));

const card = (video: { video_id: string }) => <p key={video.video_id}>{video.video_id}</p>;

describe('VirtualVideoGrid', () => {
  it('draws the videos in rows of two on a narrow screen and says how many are shown', () => {
    renderWatch(
      <VirtualVideoGrid
        videos={videos(5)}
        renderCard={card}
        hasMore={false}
        loadingMore={false}
        onMore={vi.fn()}
      />,
    );

    const rows = [...screen.getByTestId('watch-video-grid').children];
    expect(rows.map((row) => row.textContent)).toEqual([
      'video-0video-1',
      'video-2video-3',
      'video-4',
    ]);
    expect(screen.getByText('5 videos shown')).toHaveAttribute('role', 'status');
    expect(screen.queryByText("That's all of them.")).not.toBeInTheDocument();
  });

  it('asks for more when the end is near, and offers a button that does the same', async () => {
    const onMore = vi.fn();
    renderWatch(
      <VirtualVideoGrid
        videos={videos(4)}
        renderCard={card}
        hasMore
        loadingMore={false}
        onMore={onMore}
      />,
    );

    expect(onMore).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: 'Show more' }));
    expect(onMore).toHaveBeenCalledTimes(2);
  });

  it('does not ask again while more are loading, and says where a long list ends', () => {
    const onMore = vi.fn();
    const { rerender } = renderWatch(
      <VirtualVideoGrid videos={videos(4)} renderCard={card} hasMore loadingMore onMore={onMore} />,
    );

    expect(onMore).not.toHaveBeenCalled();
    expect(screen.getByText('Loading more…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Show more' })).not.toBeInTheDocument();

    rerender(
      <VirtualVideoGrid
        videos={videos(24)}
        renderCard={card}
        hasMore={false}
        loadingMore={false}
        onMore={onMore}
      />,
    );
    expect(screen.getByText("That's all of them.")).toBeInTheDocument();
  });
});
