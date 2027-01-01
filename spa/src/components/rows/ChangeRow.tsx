import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { PartsRow } from './PartsRow';

const PART = 'change';

/** One setting in a list: its name, how it is now, and a button that opens
 *  what changes it. */
export function ChangeRow({
  title,
  what = title,
  heading = title,
  state,
  buttons,
  action,
  children,
}: {
  title: string;
  /** What "Change" changes, when the title doesn't name it. */
  what?: string;
  /** Shown in the title's place, such as a link. */
  heading?: ReactNode;
  state?: ReactNode;
  /** Before the button. */
  buttons?: ReactNode;
  /** The button's words, when "Change" doesn't say enough. */
  action?: string;
  children: ReactNode;
}) {
  const { t } = useTranslation('common');
  const change = t('actions.change');
  return (
    <PartsRow
      title={heading}
      state={state}
      aside={buttons}
      parts={[
        {
          id: PART,
          button: action ?? change,
          name: action ?? t('actions.of', { action: change, name: what }),
          content: children,
        },
      ]}
    />
  );
}
