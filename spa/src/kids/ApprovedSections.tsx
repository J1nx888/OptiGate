import { faChevronDown } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Accordion from '@mui/material/Accordion';
import AccordionDetails from '@mui/material/AccordionDetails';
import AccordionSummary from '@mui/material/AccordionSummary';
import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Link from '@mui/material/Link';
import Skeleton from '@mui/material/Skeleton';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import {
  type ApprovedItem,
  approvedKey,
  type ApprovedSection,
  approvedKeys,
  kidsActions,
  useApprovedItemsQuery,
  useApprovedQuery,
} from './api';

/** The service's own site learns nothing about where the visit came from. */
const EXTERNAL_REL = 'noopener noreferrer';

/**
 * What is approved for this person (internal #226): one collapsed section per
 * service, whose items load when it is opened. Nothing here knows about
 * one service: the sections, kinds and links all come from the server.
 */
export function ApprovedSections({ newKeys }: { newKeys: ReadonlySet<string> }) {
  const { t } = useTranslation('kids');
  const sections = useApprovedQuery();

  if (sections.isPending) return <Skeleton variant="rounded" height={56} sx={{ mt: 4 }} />;

  if (sections.isError) {
    return (
      <Alert severity="error" sx={{ mt: 4 }}>
        {t('errors.unreachable')}
      </Alert>
    );
  }

  if (sections.data.length === 0) return null;

  return (
    <Box component="section" aria-labelledby="kids-mine-heading" sx={{ mt: 4 }}>
      <Typography id="kids-mine-heading" variant="h6" component="h2">
        {t('mine.heading')}
      </Typography>
      <Typography color="text.secondary" sx={{ mb: 2 }}>
        {t('mine.intro')}
      </Typography>
      {sections.data.map((section) => (
        <SectionPanel key={section.integration} section={section} newKeys={newKeys} />
      ))}
    </Box>
  );
}

function SectionPanel({
  section,
  newKeys,
}: {
  section: ApprovedSection;
  newKeys: ReadonlySet<string>;
}) {
  const { t } = useTranslation('kids');
  const summary = section.counts
    .map(({ kind, count }) =>
      t(`mine.count.${kind}`, { count, defaultValue: t('mine.count.other', { count }) }),
    )
    .join(', ');

  return (
    <Accordion
      disableGutters
      variant="outlined"
      slotProps={{ transition: { unmountOnExit: true } }}
    >
      <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1 }}>
          <Typography component="span" sx={{ fontWeight: 600 }}>
            {section.service}
          </Typography>{' '}
          <Typography component="span" color="text.secondary">
            {summary}
          </Typography>
          {section.blocked && (
            <Chip
              size="small"
              color="warning"
              variant="outlined"
              label={t(`tiles.blocked.${section.blocked.kind}`, { name: section.blocked.name })}
            />
          )}
        </Box>
      </AccordionSummary>
      <AccordionDetails>
        {section.blocked && (
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {t('mine.blocked_links')}
          </Typography>
        )}
        {section.counts.map(({ kind, count }) => (
          <KindList key={kind} section={section} kind={kind} count={count} newKeys={newKeys} />
        ))}
        <AskForMore section={section} />
      </AccordionDetails>
    </Accordion>
  );
}

function AskForMore({ section }: { section: ApprovedSection }) {
  const { t } = useTranslation('kids');

  if (section.external) {
    return (
      <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
        {t('mine.ask.site')}
      </Typography>
    );
  }

  return (
    <Typography variant="body2" sx={{ mt: 2 }}>
      {section.blocked ? (
        t('mine.ask.watch_page')
      ) : (
        <Link href={section.url}>{t('mine.ask.watch_page')}</Link>
      )}
    </Typography>
  );
}

function KindList({
  section,
  kind,
  count,
  newKeys,
}: {
  section: ApprovedSection;
  kind: string;
  count: number;
  newKeys: ReadonlySet<string>;
}) {
  const { t } = useTranslation('kids');
  const headingId = `kids-mine-${section.integration}-${kind}`;
  const heading = (
    <Typography id={headingId} variant="subtitle2" component="h3" sx={{ mt: 1 }}>
      {t(`mine.kind.${kind}`, { defaultValue: t('mine.kind.other') })}
    </Typography>
  );

  if (count === 0) {
    return (
      <>
        {heading}
        <Typography variant="body2" color="text.secondary">
          {t('mine.nothing')}
        </Typography>
      </>
    );
  }

  return (
    <>
      {heading}
      <KindItems section={section} kind={kind} headingId={headingId} newKeys={newKeys} />
    </>
  );
}

function KindItems({
  section,
  kind,
  headingId,
  newKeys,
}: {
  section: ApprovedSection;
  kind: string;
  headingId: string;
  newKeys: ReadonlySet<string>;
}) {
  const { t } = useTranslation('kids');
  const items = useApprovedItemsQuery(section.integration, kind);

  if (items.isPending) return <Skeleton variant="rounded" height={48} />;

  if (items.isError) return <Alert severity="error">{t('errors.unreachable')}</Alert>;

  const rows = items.data.pages.flatMap((page) => page.items);

  return (
    <>
      <Stack
        component="ul"
        aria-labelledby={headingId}
        spacing={0}
        sx={{ listStyle: 'none', p: 0, m: 0 }}
      >
        {rows.map((item) => (
          <ApprovedRow
            key={item.target_id}
            item={item}
            linkable={section.blocked === null}
            isNew={newKeys.has(approvedKey(item.integration, item.kind, item.target_id))}
          />
        ))}
      </Stack>
      {items.hasNextPage && (
        <Button
          loading={items.isFetchingNextPage}
          onClick={() => {
            void items.fetchNextPage();
          }}
        >
          {t('mine.more')}
        </Button>
      )}
    </>
  );
}

function ApprovedRow({
  item,
  linkable,
  isNew,
}: {
  item: ApprovedItem;
  linkable: boolean;
  isNew: boolean;
}) {
  const { t } = useTranslation('kids');
  const queryClient = useQueryClient();
  const target = { integration: item.integration, kind: item.kind, target_id: item.target_id };

  const change = useMutation({
    mutationFn: () =>
      item.hidden ? kidsActions.putBackApproved(target) : kidsActions.removeApproved(target),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: approvedKeys.all }),
  });

  const title = (
    <Typography
      sx={{ overflowWrap: 'anywhere', color: item.hidden ? 'text.secondary' : undefined }}
    >
      {item.title}
    </Typography>
  );

  return (
    <Box component="li" sx={{ py: 1, borderTop: 1, borderColor: 'divider' }}>
      <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center' }}>
        {item.thumbnail_url ? (
          <Box
            component="img"
            src={item.thumbnail_url}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            sx={{
              width: 56,
              height: 32,
              objectFit: 'cover',
              borderRadius: 1,
              flex: 'none',
              opacity: item.hidden ? 0.5 : 1,
            }}
          />
        ) : null}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {item.link && linkable ? (
            <Link
              href={item.link}
              underline="hover"
              color="inherit"
              rel={item.external ? EXTERNAL_REL : undefined}
              target={item.external ? '_blank' : undefined}
            >
              {title}
            </Link>
          ) : (
            title
          )}
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.25 }}>
            {isNew && (
              <Chip size="small" color="primary" variant="outlined" label={t('news.new')} />
            )}
            {item.hidden && <Chip size="small" label={t('mine.hidden')} />}
            {item.notes.map((note) => (
              <Chip
                key={note}
                size="small"
                variant="outlined"
                label={t(`mine.note.${note}`, { defaultValue: note })}
              />
            ))}
          </Box>
        </Box>
        <Button
          size="small"
          loading={change.isPending}
          aria-label={t(item.hidden ? 'mine.put_back_label' : 'mine.remove_label', {
            title: item.title,
          })}
          onClick={() => {
            change.mutate();
          }}
          sx={{ flex: 'none' }}
        >
          {t(item.hidden ? 'mine.put_back' : 'mine.remove')}
        </Button>
      </Box>
      {change.isError && (
        <Alert severity="error" sx={{ mt: 1 }}>
          {t('mine.change_failed')}
        </Alert>
      )}
    </Box>
  );
}
