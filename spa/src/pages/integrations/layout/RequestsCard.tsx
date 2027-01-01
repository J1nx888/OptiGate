import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';

import { RequestRow } from './RequestRow';

interface AskedFor {
  title: string;
  created_at: string;
  requester: { name: string };
}

/** What the children asked for and nobody answered yet. */
export function RequestsCard({ enabled, children }: { enabled: boolean; children: ReactNode[] }) {
  const { t } = useTranslation('integrations');
  return (
    <SectionCard title={t('page.waiting_title')} highlight={children.length > 0}>
      {children.length > 0 ? (
        <ListRows label={t('page.waiting_title')}>{children}</ListRows>
      ) : (
        <Hint>{t(enabled ? 'page.nothing_waiting' : 'page.nothing_waiting_off')}</Hint>
      )}
    </SectionCard>
  );
}

/** One request: what for, by whom and when, and its answers. A note for the
 *  child, what the answer covers and blocking are under More. */
export function RequestItem({
  request,
  heading,
  about,
  previous,
  answers,
  more,
}: {
  request: AskedFor;
  heading: ReactNode;
  /** What kind of thing it is, and what an answer does when that isn't plain. */
  about: ReactNode;
  /** That it was declined before. */
  previous?: ReactNode;
  /** The buttons; `note` is what the parent typed for the child. */
  answers: (note: string | undefined) => ReactNode;
  more: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const [note, setNote] = useState<string>();
  const [open, setOpen] = useState(false);
  return (
    <RequestRow
      heading={heading}
      about={about}
      child={request.requester.name}
      askedAt={request.created_at}
      actions={
        <>
          {answers(note)}
          <Button
            size="small"
            aria-expanded={open}
            aria-label={t('page.more_about', { title: request.title })}
            onClick={() => {
              setOpen(!open);
            }}
          >
            {t('page.more')}
          </Button>
        </>
      }
      below={
        <Collapse in={open} unmountOnExit>
          <Stack spacing={1.5} sx={{ alignItems: 'flex-start', pb: 1 }}>
            <TextField
              size="small"
              label={t('page.note')}
              value={note ?? ''}
              onChange={(e) => {
                setNote(e.target.value);
              }}
              sx={{ width: '100%', maxWidth: 360 }}
            />
            {more}
          </Stack>
        </Collapse>
      }
    >
      {previous}
    </RequestRow>
  );
}
