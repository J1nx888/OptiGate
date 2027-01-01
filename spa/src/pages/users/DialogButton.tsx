import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import { type ReactNode, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { SectionNesting } from '@/components/sectionNesting';
import { UnsavedText } from '@/components/unsavedText';
import { useConfirm } from '@/hooks/useConfirm';

/** A button and the dialog it opens, whose cards show as parts of it. It
 *  asks before it closes on text its content reports as unsaved. */
export function DialogButton({
  label,
  title = label,
  children,
}: {
  label: string;
  /** The dialog's title, when the button's words are too short for it. */
  title?: string;
  /** The dialog's content; a function when the content closes it. */
  children: ReactNode | ((close: () => void) => ReactNode);
}) {
  const { t } = useTranslation('users');
  const titleId = useId();
  const [open, setOpen] = useState(false);
  const [unsaved, setUnsaved] = useState(false);
  const confirm = useConfirm();
  const close = () => {
    setOpen(false);
  };
  const dismiss = async () => {
    const ok =
      !unsaved ||
      (await confirm({
        title: t('child.unsaved_title'),
        body: t('child.unsaved'),
        confirmLabel: t('child.unsaved_close'),
        cancelLabel: t('child.unsaved_stay'),
      }));
    if (ok) close();
  };
  return (
    <>
      <Button
        size="small"
        variant="outlined"
        aria-label={title === label ? label : `${label}: ${title}`}
        onClick={() => {
          setOpen(true);
        }}
      >
        {label}
      </Button>
      <Dialog
        open={open}
        onClose={() => void dismiss()}
        fullWidth
        maxWidth="md"
        aria-labelledby={titleId}
      >
        <DialogTitle id={titleId}>{title}</DialogTitle>
        <DialogContent>
          <SectionNesting.Provider value>
            <UnsavedText.Provider value={setUnsaved}>
              {typeof children === 'function' ? children(close) : children}
            </UnsavedText.Provider>
          </SectionNesting.Provider>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => void dismiss()}>{t('child.close')}</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
