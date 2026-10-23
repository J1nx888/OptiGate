import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';

import { allowlistKeys } from '@/api/endpoints/allowlist';
import { domainKeys } from '@/api/endpoints/domains';
import { integrationKeys } from '@/api/endpoints/integrations';
import { metaKeys } from '@/api/endpoints/meta';
import {
  type ApproveInput,
  type ApproveResult,
  type ConfirmWiden,
  reportApi,
  reportKeys,
} from '@/api/endpoints/report';
import { userKeys } from '@/api/endpoints/users';
import type { ApiError } from '@/api/errors';
import { pushNotice } from '@/stores/noticeStore';

export const REPORT_INVALIDATE = [
  reportKeys.all,
  domainKeys.all,
  allowlistKeys.all,
  userKeys.all,
  integrationKeys.crunchyroll,
];

export interface WidenOffer {
  input: ApproveInput;
  offer: ConfirmWiden;
}

/** Approve from the Report. The server answers with one of four outcomes
 *  (the internal planning notes section 2c) instead of the classic page's four different
 *  redirects; only "approved" and "in_allowlist_group" carry a notice. */
export function useApprove() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [widen, setWiden] = useState<WidenOffer | null>(null);
  const mutation = useMutation<ApproveResult, ApiError, ApproveInput>({
    mutationFn: reportApi.approve,
    onSuccess: async (result, input) => {
      switch (result.outcome) {
        case 'approved':
          pushNotice(result.notice);
          setWiden(null);
          break;
        case 'review_path':
          await navigate(
            `/domains/${String(result.domain_id)}?prefill_path=${encodeURIComponent(result.prefill_path)}`,
          );
          break;
        case 'confirm_widen':
          setWiden({ input, offer: result });
          break;
        case 'in_allowlist_group':
          pushNotice(result.notice);
          await navigate(`/allowlist-groups/${String(result.group_id)}`);
          break;
      }
    },
    onError: (error) => {
      // The specific "nothing to approve" sentence lives in report.json.
      const reason = error.params.reason;
      pushNotice({
        code:
          error.code === 'report.approve.unapprovable' && typeof reason === 'string'
            ? `report:unapprovable.${reason}`
            : error.code,
        text: error.message,
        params: error.params,
        level: 'error',
      });
      setWiden(null);
    },
    onSettled: async () => {
      await Promise.all(
        [...REPORT_INVALIDATE, metaKeys.all].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
    },
  });
  return {
    approve: mutation.mutate,
    pending: mutation.isPending,
    widen,
    closeWiden: () => {
      setWiden(null);
    },
  };
}
