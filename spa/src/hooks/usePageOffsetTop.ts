import { useEffect, useState } from 'react';

/** How far down the page an element starts, kept current as the page
 *  above it grows or shrinks. A list that draws only the rows near the
 *  screen needs it to know which rows those are. */
export function usePageOffsetTop(): [(node: HTMLElement | null) => void, number] {
  const [node, setNode] = useState<HTMLElement | null>(null);
  const [top, setTop] = useState(0);

  useEffect(() => {
    if (!node) return undefined;

    const measure = () => {
      const next = Math.round(node.getBoundingClientRect().top + window.scrollY);
      setTop((previous) => (previous === next ? previous : next));
    };
    measure();

    // Anything that moves the element changes the page's height.
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(document.body);

    return () => {
      observer.disconnect();
    };
  }, [node]);

  return [setNode, top];
}
