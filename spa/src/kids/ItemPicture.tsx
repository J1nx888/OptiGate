import { faBook } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Box from '@mui/material/Box';
import { useState } from 'react';

/** The kind whose pictures are upright, and which has an icon without one. */
const BOOK = 'book';
const COVER = { width: 40, height: 60 };
const COVER_CORNERS = '4px';
const WIDE = { width: 56, height: 32 };

/** A service may answer a missing picture with one this wide. */
const EMPTY_WIDTH = 1;

interface Size {
  width: number;
  height: number;
}

/** An approved thing's picture: a book's is its cover, or a book icon when
 *  it has none. */
export function ItemPicture({
  kind,
  url,
  faded = false,
  wide = WIDE,
}: {
  kind: string;
  url: string | null;
  faded?: boolean;
  /** The size of any picture but a cover. */
  wide?: Size;
}) {
  const [missing, setMissing] = useState(false);
  const isBook = kind === BOOK;
  const look = {
    ...(isBook ? COVER : wide),
    borderRadius: isBook ? COVER_CORNERS : 1,
    flex: 'none',
    opacity: faded ? 0.5 : 1,
  };

  if (url && !(isBook && missing)) {
    return (
      <Box
        component="img"
        src={url}
        alt=""
        loading="lazy"
        referrerPolicy="no-referrer"
        onLoad={(event) => {
          setMissing(event.currentTarget.naturalWidth <= EMPTY_WIDTH);
        }}
        onError={() => {
          setMissing(true);
        }}
        sx={{ ...look, objectFit: 'cover' }}
      />
    );
  }

  if (!isBook) return null;

  return (
    <Box
      sx={{
        ...look,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        bgcolor: 'action.hover',
        color: 'text.secondary',
      }}
    >
      <FontAwesomeIcon icon={faBook} aria-hidden />
    </Box>
  );
}
