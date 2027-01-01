import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { ApiError } from '@/api/errors';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useSettledValue } from '@/hooks/useSettledValue';
import { useServerText } from '@/i18n/useServerText';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { twitchApi, type TwitchCategory, twitchKeys, useCategorySearch } from './api';
import { useTwitchText } from './text';

/** Finds one of Twitch's categories and blocks it for everyone. */
export function CategorySearch({ canSearch }: { canSearch: boolean }) {
  const t = useTwitchText();
  const serverText = useServerText();
  const confirm = useConfirm();
  const [typed, setTyped] = useState('');
  const query = useSettledValue(typed.trim());
  const found = useCategorySearch(canSearch ? query : '');
  const block = useActionMutation({
    mutationFn: twitchApi.blockCategory,
    invalidate: [twitchKeys.view, twitchKeys.categories(query)],
  });
  const categories = found.data?.categories ?? [];

  const askBlock = async ({ id, name }: TwitchCategory) => {
    const agreed = await confirm({
      body: t('blocked.confirm_category', { title: name }),
      confirmLabel: t('blocked.category_block'),
      destructive: true,
    });
    if (agreed) block.mutate({ category_id: id, name });
  };
  return (
    <Stack spacing={1} sx={{ mb: 1 }}>
      <TextField
        type="search"
        size="small"
        label={t('blocked.category_search')}
        value={typed}
        disabled={!canSearch}
        onChange={(e) => {
          setTyped(e.target.value);
        }}
        sx={{ width: '100%', maxWidth: 360 }}
      />
      {found.isError && <Alert severity="error">{serverText(ApiError.from(found.error))}</Alert>}
      {query && found.isSuccess && categories.length === 0 && (
        <Hint>{t('blocked.category_none')}</Hint>
      )}
      {categories.length > 0 && (
        <ListRows label={t('blocked.category_search')}>
          {categories.map((category) => (
            <ListRow
              key={category.id}
              actions={
                category.blocked ? (
                  <Hint component="span">{t('blocked.category_blocked')}</Hint>
                ) : (
                  <Button
                    size="small"
                    color="error"
                    disabled={block.isPending}
                    aria-label={t('blocked.category_block_named', { name: category.name })}
                    onClick={() => void askBlock(category)}
                  >
                    {t('blocked.category_block')}
                  </Button>
                )
              }
            >
              {category.name}
            </ListRow>
          ))}
        </ListRows>
      )}
    </Stack>
  );
}
