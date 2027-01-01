import Autocomplete from '@mui/material/Autocomplete';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import { type SearchKind, type SearchResult, useSearchQuery } from '@/api/endpoints/home';
import { useNavLabel } from '@/components/shell/useNavLabel';
import { useSettledValue } from '@/hooks/useSettledValue';
import { NAV_PAGES } from '@/navigation';
import { phonePath } from '@/pages/devices/sections';

interface Found {
  kind: SearchKind | 'page';
  label: string;
  detail: string | null;
  to: string;
}

const PATHS: Record<SearchKind, (id: number) => string> = {
  person: (id) => `/users/${String(id)}`,
  group: (id) => `/groups/${String(id)}`,
  device: (id) => `/devices/${String(id)}`,
  app: (id) => phonePath(id, 'apps'),
  site: (id) => `/domains/${String(id)}`,
  always_allowed: (id) => `/allowlist/${String(id)}`,
  category: (id) => `/categories/${String(id)}`,
  schedule: (id) => `/schedules/${String(id)}`,
};

const fromServer = ({ kind, id, label, detail }: SearchResult): Found => ({
  kind,
  label,
  detail,
  to: PATHS[kind](id),
});

/** One box to get anywhere by name. The menu's pages are matched here, the
 *  household's own things by the server. */
export function HomeSearch() {
  const { t } = useTranslation('home');
  const navigate = useNavigate();
  const title = useNavLabel();
  const [text, setText] = useState('');
  const [open, setOpen] = useState(false);
  const typed = text.trim();
  const settled = useSettledValue(typed);
  const search = useSearchQuery(typed && settled);

  const pages = NAV_PAGES.map((page): Found => ({
    kind: 'page',
    label: title(page.key),
    detail: null,
    to: page.to,
  })).filter((page) => page.label.toLowerCase().includes(typed.toLowerCase()));
  const options = typed ? [...(search.data ?? []).map(fromServer), ...pages] : [];

  return (
    <Autocomplete<Found>
      options={options}
      // The server matches more than the label (an address, a hostname).
      filterOptions={(found) => found}
      groupBy={(found) => t(`search.kinds.${found.kind}`)}
      getOptionLabel={(found) => found.label}
      getOptionKey={(found) => `${found.kind} ${found.to} ${found.label}`}
      value={null}
      inputValue={text}
      onInputChange={(_event, value) => {
        setText(value);
      }}
      onChange={(_event, found) => {
        if (found) void navigate(found.to);
      }}
      open={open && typed !== ''}
      onOpen={() => {
        setOpen(true);
      }}
      onClose={() => {
        setOpen(false);
      }}
      loading={search.isFetching}
      loadingText={t('search.loading')}
      noOptionsText={t('search.nothing', { text: typed })}
      autoHighlight
      forcePopupIcon={false}
      id="home-search"
      renderOption={({ key, ...props }, found) => (
        <li key={key} {...props}>
          <Stack sx={{ minWidth: 0 }}>
            <Typography noWrap>{found.label}</Typography>
            {found.detail && (
              <Typography variant="caption" color="text.secondary" noWrap>
                {found.detail}
              </Typography>
            )}
          </Stack>
        </li>
      )}
      renderInput={(params) => (
        <TextField {...params} type="search" label={t('search.label')} size="small" />
      )}
      sx={{ mb: 2, maxWidth: 560, '& .MuiInputBase-root': { bgcolor: 'background.paper' } }}
    />
  );
}
