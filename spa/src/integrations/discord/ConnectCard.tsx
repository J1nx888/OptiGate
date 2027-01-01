import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Typography from '@mui/material/Typography';
import { useQuery } from '@tanstack/react-query';
import { DateTime } from 'luxon';
import { useEffect, useState } from 'react';

import { kidsApi } from '@/kids/api';

import { useDiscordText } from './text';

/** integrations/discord/kids_api.py's account answer. */
interface AccountAnswer {
  /** Discord is on for this person and the application is set up. */
  available: boolean;
  account: {
    name: string;
    connected_at: string | null;
    checked_at: string | null;
    reconnect_needed: boolean;
  } | null;
}

// Where the box starts a connect: a full page load, Discord's consent
// screen is its own site.
const CONNECT_URL = '/kids/api/v1/discord/connect';
const OUTCOMES = ['connected', 'declined', 'failed', 'unavailable', 'busy'] as const;
type Outcome = (typeof OUTCOMES)[number];
const PARAM = 'discord';

/** How the last connect ended, from the `?discord=` the box came back
 *  with; read once, then taken off the address. */
function useOutcome(): Outcome | null {
  const [outcome] = useState<Outcome | null>(() => {
    const value = new URLSearchParams(window.location.search).get(PARAM);
    return OUTCOMES.find((known) => known === value) ?? null;
  });
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has(PARAM)) return;
    url.searchParams.delete(PARAM);
    window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
  }, []);
  return outcome;
}

/** Connect Discord on the Kids Dashboard (internal #140 step B6; mockup approved
 *  2026-11-27): so a parent sees which servers the child is in. Nothing
 *  while connecting isn't possible for this person. */
export function ConnectCard() {
  const t = useDiscordText();
  const outcome = useOutcome();
  const query = useQuery({
    queryKey: ['kids', 'discord', 'account'],
    queryFn: async () => (await kidsApi.get<AccountAnswer>('/discord/account')).data,
  });

  const answer = query.data;
  if (!answer || (!answer.available && !answer.account)) return null;
  const { account } = answer;

  return (
    <Card variant="outlined" sx={{ mt: 1.5 }} component="section" aria-labelledby="kids-discord">
      <CardContent>
        <Typography id="kids-discord" sx={{ fontWeight: 600 }}>
          {t('kids.connect.title')}
        </Typography>
        {outcome && (
          <Alert severity={outcome === 'connected' ? 'success' : 'warning'} sx={{ my: 1 }}>
            {t(`kids.connect.outcome.${outcome}`)}
          </Alert>
        )}
        {account && !account.reconnect_needed ? (
          <Typography variant="body2" color="text.secondary">
            {t('kids.connect.connected', { name: account.name })}
            {account.checked_at &&
              ` · ${t('kids.connect.checked', {
                when: DateTime.fromISO(account.checked_at).toRelativeCalendar() ?? '',
              })}`}
          </Typography>
        ) : (
          <>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
              {account ? t('kids.connect.reconnect') : t('kids.connect.intro')}
            </Typography>
            {answer.available && (
              <Button variant="contained" fullWidth href={CONNECT_URL}>
                {account ? t('kids.connect.reconnect_button') : t('kids.connect.button')}
              </Button>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
