import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type ApprovedPage, domainsApi, NO_RULE_YET } from '@/api/endpoints/domains';
import type { ApiError } from '@/api/errors';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { DOMAIN_INVALIDATE, RICH } from './shared';

/** Approve one specific page for the filtered person. The server says when the
 *  site has no rule yet; a new one blocks it for everyone else, so that is
 *  asked first. */
export function ApprovePageCard({ userId, userName }: { userId: number; userName: string }) {
  const { t } = useTranslation('domains');
  const confirm = useConfirm();
  const form = useForm<{ url: string }>({ defaultValues: { url: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['url']);
  const approve = useActionMutation({
    mutationFn: domainsApi.approvePage,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => {
      form.reset({ url: '' });
    },
    onError: (error, page) => {
      if (error.code !== NO_RULE_YET) return fieldErrors(error);
      void askForNewRule(page, error);
      return true;
    },
  });
  // The server's own names: another person can be picked by the time it answers.
  const askForNewRule = async (page: ApprovedPage, { params }: ApiError) => {
    const agreed = await confirm({
      title: t('approve_page.new_rule.title', params),
      body: t('approve_page.new_rule.body', params),
      points: [t('approve_page.new_rule.child', params), t('approve_page.new_rule.others')],
      confirmLabel: t('approve_page.new_rule.confirm'),
    });
    if (agreed) approve.mutate({ ...page, new_rule: true });
  };
  return (
    <SectionCard title={t('approve_page.title', { name: userName })}>
      <Hint>
        <Trans t={t} i18nKey="approve_page.hint" values={{ name: userName }} components={RICH} />
      </Hint>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('approve_page.submit')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            approve.mutate({ user_id: userId, url: v.url, new_rule: false });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="url"
          type="url"
          size="small"
          label={t('approve_page.url')}
          placeholder={t('approve_page.url_placeholder')}
          rules={{ required: t('required') }}
          sx={{ flex: 1, minWidth: 280 }}
        />
        <Button type="submit" variant="contained" disabled={approve.isPending}>
          {t('approve_page.submit')}
        </Button>
      </Stack>
    </SectionCard>
  );
}
