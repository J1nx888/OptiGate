/** The names that occur more than once, ignoring case, each as it was given. */
export function repeatedNames(names: readonly string[]): Set<string> {
  const times = new Map<string, number>();
  const folded = (name: string) => name.toLocaleLowerCase();
  names.forEach((name) => times.set(folded(name), (times.get(folded(name)) ?? 0) + 1));
  return new Set(names.filter((name) => (times.get(folded(name)) ?? 0) > 1));
}
