import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Skeleton from '@mui/material/Skeleton';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { useDescriptionQuery } from './api';
import { linkParts } from './links';

const SECTION_ID = 'watch-description';

/** Sits in the player's button bar, which is always on screen: the
 *  description is below the video and easy to miss (owner request
 *  2026-10-03). Pressing it scrolls the description into view. Not shown
 *  when the video has no description. */
export function DescriptionButton({ videoId }: { videoId: string }) {
  const { t } = useTranslation('watch');
  const query = useDescriptionQuery(videoId);
  if (!query.data?.trim()) return null;
  return (
    <Button
      onClick={() => {
        const section = document.getElementById(SECTION_ID);
        section?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        section?.focus({ preventScroll: true });
      }}
    >
      {t('player.see_description')}
    </Button>
  );
}

/** The video's own description, under the player (owner request
 *  2026-10-03: people put useful links there). Shown as plain text; only
 *  http(s) addresses become links, opened in a new tab, where OptiGate's
 *  filtering applies as for any other site. Nothing is shown when the
 *  video has no description or it couldn't be fetched. */
export function VideoDescription({ videoId }: { videoId: string }) {
  const { t } = useTranslation('watch');
  const query = useDescriptionQuery(videoId);
  if (query.isPending) {
    return (
      <Box role="status" aria-label={t('loading')} sx={{ mt: 2 }}>
        <Skeleton width="40%" />
        <Skeleton />
        <Skeleton width="80%" />
      </Box>
    );
  }
  const text = query.data?.trim();
  if (!text) return null;
  return (
    <Box
      component="section"
      id={SECTION_ID}
      tabIndex={-1}
      aria-labelledby="watch-description-title"
      sx={{ mt: 2 }}
    >
      <Typography id="watch-description-title" variant="subtitle2" component="h3">
        {t('player.description')}
      </Typography>
      <Typography
        variant="body2"
        sx={{
          whiteSpace: 'pre-wrap',
          overflowWrap: 'anywhere',
          maxHeight: '30vh',
          overflowY: 'auto',
          mt: 0.5,
        }}
        tabIndex={0}
      >
        {linkParts(text).map((part, index) =>
          part.href ? (
            <Link key={index} href={part.href} target="_blank" rel="noopener noreferrer">
              {part.text}
            </Link>
          ) : (
            part.text
          ),
        )}
      </Typography>
    </Box>
  );
}
