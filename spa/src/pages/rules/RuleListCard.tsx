import Collapse from '@mui/material/Collapse';
import { type ReactNode, useState } from 'react';

import { AddToggle } from '@/components/AddToggle';
import { SectionCard } from '@/components/SectionCard';

/** A Rules tab's list, with the button that opens the form to add to it. */
export function RuleListCard({
  title,
  addLabel,
  addForm,
  children,
}: {
  title: string;
  addLabel: string;
  /** The form; it calls `close` once it has added something. */
  addForm: (close: () => void) => ReactNode;
  children: ReactNode;
}) {
  const [adding, setAdding] = useState(false);
  const close = () => {
    setAdding(false);
  };
  return (
    <SectionCard
      title={title}
      actions={<AddToggle label={addLabel} adding={adding} onChange={setAdding} />}
    >
      <Collapse in={adding} unmountOnExit>
        {addForm(close)}
      </Collapse>
      {children}
    </SectionCard>
  );
}
