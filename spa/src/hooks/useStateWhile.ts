import { useState } from 'react';

/** State that starts again from `initial` whenever `subject`, what it is
 *  about, changes. Unlike a `key`, the rest of the component stays. */
export function useStateWhile<T>(subject: string, initial: T) {
  const [about, setAbout] = useState(subject);
  const [value, setValue] = useState(initial);
  if (about !== subject) {
    setAbout(subject);
    setValue(initial);
  }
  return [value, setValue] as const;
}
