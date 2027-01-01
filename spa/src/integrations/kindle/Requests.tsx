import Button from '@mui/material/Button';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { ItemLink } from '@/components/ItemLink';
import { useActionMutation } from '@/hooks/useActionMutation';
import { DeclineButton } from '@/pages/integrations/layout/DeclineButton';
import { RequestRow } from '@/pages/integrations/layout/RequestRow';
import { RequestsCard } from '@/pages/integrations/layout/RequestsCard';

import { kindleApi, kindleKeys, type KindleRequest, MAX_TITLE_LENGTH } from './api';
import { useBookTitle, useKindleText } from './text';

/** Books a child was refused and asked for: Activity's own requests,
 *  answered in either place. */
export function Requests({ enabled, requests }: { enabled: boolean; requests: KindleRequest[] }) {
  return (
    <RequestsCard enabled={enabled}>
      {requests.map((request) => (
        <Item key={request.id} request={request} />
      ))}
    </RequestsCard>
  );
}

function Item({ request }: { request: KindleRequest }) {
  const t = useKindleText();
  const [typed, setTyped] = useState('');
  const decide = useActionMutation({
    mutationFn: kindleApi.decide,
    invalidate: [kindleKeys.view],
  });
  const { requester, asin } = request;
  const title = useBookTitle()({ title: request.title, asin: asin ?? '?' });
  return (
    <RequestRow
      heading={
        <ItemLink integration="kindle" kind="book" id={asin}>
          {title}
        </ItemLink>
      }
      about={t(request.sample ? 'requests.about_sample' : 'requests.about')}
      child={requester.name}
      askedAt={request.asked_at}
      actions={
        <>
          <Button
            size="small"
            variant="contained"
            disabled={decide.isPending || requester.user_id === null || asin === null}
            aria-label={t('requests.approve_named', { title, name: requester.name })}
            onClick={() => {
              decide.mutate({ requestId: request.id, action: 'approve', title: typed });
            }}
          >
            {t('books.approve')}
          </Button>
          <DeclineButton
            title={title}
            busy={decide.isPending}
            onDecline={() => {
              decide.mutate({ requestId: request.id, action: 'decline' });
            }}
          />
        </>
      }
    >
      {request.title === null && (
        <TextField
          size="small"
          autoComplete="off"
          label={t('requests.title_for', { title })}
          value={typed}
          slotProps={{ htmlInput: { maxLength: MAX_TITLE_LENGTH } }}
          onChange={(e) => {
            setTyped(e.target.value);
          }}
          sx={{ mt: 1, width: '100%', maxWidth: 360 }}
        />
      )}
    </RequestRow>
  );
}
