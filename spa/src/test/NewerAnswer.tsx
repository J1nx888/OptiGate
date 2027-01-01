import { type ReactNode, useState } from 'react';

/** Shows `children` with one answer of the server's, and with the next one
 *  once "newer answer" is pressed: what a page gets when it starts from an
 *  answer it had before. */
export function NewerAnswer<T>({
  first,
  next,
  children,
}: {
  first: T;
  next: T;
  children: (answer: T) => ReactNode;
}) {
  const [answer, setAnswer] = useState(first);
  return (
    <>
      {children(answer)}
      <button
        type="button"
        onClick={() => {
          setAnswer(next);
        }}
      >
        newer answer
      </button>
    </>
  );
}
