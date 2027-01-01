import { useConfirm } from '@/hooks/useConfirm';

import type { CuratedText } from './text';

/** Asks before blocking from a request: blocking declines it, and any
 *  other request waiting for the same thing. */
export function useConfirmBlock(text: CuratedText) {
  const confirm = useConfirm();
  return (title: string) =>
    confirm({
      body: text('requests.confirm_block', { title }),
      confirmLabel: text('requests.block'),
      destructive: true,
    });
}
