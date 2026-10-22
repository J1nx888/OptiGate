/** Only in-app paths are honoured as a post-login destination; anything
 *  else (another origin, a protocol-relative URL) falls back to the Report. */
export function safeNext(raw: string | null): string {
  if (!raw?.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) return '/report';
  return raw;
}
