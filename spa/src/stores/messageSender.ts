// The name a parent's messages are from (internal #532), remembered in this
// browser only: each parent's own browser keeps theirs. Storage can throw
// (private mode, storage disabled); the form then just starts empty.
const KEY = 'optigate.message-sender';

export function rememberedSender(): string {
  try {
    return window.localStorage.getItem(KEY) ?? '';
  } catch {
    return '';
  }
}

export function rememberSender(name: string): void {
  try {
    window.localStorage.setItem(KEY, name);
  } catch {
    /* not remembered, still works */
  }
}
