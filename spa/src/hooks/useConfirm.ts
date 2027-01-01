import { useTranslation } from 'react-i18next';

import { useConfirmStore } from '@/stores/confirmStore';

interface ConfirmOptions {
  title?: string;
  body: string;
  /** What will happen, one line each (an integration's on/off popup). */
  points?: string[];
  confirmLabel?: string;
  /** What not doing it means, when "Cancel" would mislead. */
  cancelLabel?: string;
  destructive?: boolean;
}

/** Replacement for the legacy onclick="return confirm(...)". Resolves to
 *  true only if the admin confirmed. Server-side checks still apply; this
 *  is a UX guard, same as before. */
export function useConfirm() {
  const { t } = useTranslation();
  const open = useConfirmStore((s) => s.open);
  return (options: ConfirmOptions) =>
    open({
      title: options.title ?? t('confirm.title'),
      body: options.body,
      points: options.points,
      confirmLabel: options.confirmLabel ?? t('confirm.ok'),
      cancelLabel: options.cancelLabel,
      destructive: options.destructive ?? true,
    });
}
