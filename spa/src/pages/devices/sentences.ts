/** Facts as one line, a full stop after each; the ones that don't hold are
 *  left out. */
export const sentences = (facts: (string | false | null)[]) =>
  facts
    .filter(Boolean)
    .map((fact) => `${String(fact)}.`)
    .join(' ');
