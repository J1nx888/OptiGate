import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import { useTranslation } from 'react-i18next';

import type { QueryKey } from '@tanstack/react-query';

import type { BlockingCategory } from '@/api/endpoints/curated';
import type { NoticeResponse } from '@/api/types';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';
import { useConfirm } from '@/hooks/useConfirm';

import type { CuratedText } from './text';

/** "Categories that block <service> on the Watch page" (common/integration_categories.py): every category that
 *  carries the service's own domains, all ticked until a parent unticks one. An unticked category stops blocking
 *  the service's own domains for switched-on people's bump-enabled devices only; the rest of it, and the site in
 *  a browser, stay blocked. Shared by every integration watched on the Watch page, each with its own text and save call. */
export function CategoryScopeCard({
  categories,
  people,
  text: t,
  saveCategories,
  invalidate,
}: {
  categories: BlockingCategory[];
  people: { display_name: string; enabled: boolean }[];
  text: CuratedText;
  saveCategories: (unticked: number[]) => Promise<NoticeResponse>;
  invalidate: QueryKey[];
}) {
  const { t: common } = useTranslation('common');
  const confirm = useConfirm();
  const blocking = categories.filter((c) => c.blocks).map((c) => c.id);
  const [ticked, setTicked] = useStateWhile<ReadonlySet<number>>(
    blocking.join(),
    new Set(blocking),
  );
  const save = useActionMutation({ mutationFn: saveCategories, invalidate });
  const names = people
    .filter((p) => p.enabled)
    .map((p) => p.display_name)
    .join(', ');
  const changed = categories.some((c) => c.blocks !== ticked.has(c.id));
  // Newly unticked: these loosen blocking, so the admin agrees first.
  const loosened = categories.filter((c) => c.blocks && !ticked.has(c.id));
  return (
    <SectionCard title={t('category_scope.title')}>
      <Hint>{t('category_scope.hint')}</Hint>
      {categories.length === 0 ? (
        <Hint>{t('category_scope.empty')}</Hint>
      ) : (
        <>
          <Hint>
            {names ? t('category_scope.affects', { names }) : t('category_scope.affects_nobody')}
          </Hint>
          <FormGroup role="group" aria-label={t('category_scope.title')}>
            {categories.map((c) => (
              <FormControlLabel
                key={c.id}
                label={c.name}
                control={
                  <Checkbox
                    checked={ticked.has(c.id)}
                    onChange={(e) => {
                      const next = new Set(ticked);
                      if (e.target.checked) next.add(c.id);
                      else next.delete(c.id);
                      setTicked(next);
                    }}
                  />
                }
              />
            ))}
          </FormGroup>
          <div>
            <Button
              variant="outlined"
              disabled={!changed || save.isPending}
              onClick={async () => {
                if (
                  loosened.length > 0 &&
                  !(await confirm({
                    title: t('category_scope.confirm.title'),
                    body: names
                      ? t('category_scope.confirm.body', { names })
                      : t('category_scope.confirm.body_nobody'),
                    points: [
                      t('category_scope.confirm.lifted', {
                        categories: loosened.map((c) => c.name).join(', '),
                      }),
                      t('category_scope.confirm.rest'),
                      t('category_scope.confirm.others'),
                      t('category_scope.confirm.apps'),
                    ],
                    confirmLabel: common('confirm.agree'),
                  }))
                ) {
                  return;
                }
                save.mutate(categories.filter((c) => !ticked.has(c.id)).map((c) => c.id));
              }}
            >
              {t('category_scope.save')}
            </Button>
          </div>
        </>
      )}
    </SectionCard>
  );
}
