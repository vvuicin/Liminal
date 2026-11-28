type Edge = "top" | "bottom" | "left" | "right";
type Edges<T> = Record<Edge, T>;

/** Fade by actual card proximity on both sides of a clipping edge. */
export function viewportEdgeOpacity(viewport: HTMLElement, clip: Edges<number>, enabled: Edges<boolean>, padding: Edges<number>, rtl: boolean) {
  const opacity: Edges<number> = { top: 0, bottom: 0, left: 0, right: 0 };
  if (!Object.values(enabled).some(Boolean)) return opacity;
  const cards = Array.from(viewport.children).filter(card =>
    !card.matches(".scroll-fade-layer, .viewport-scrollbar-frame, [aria-hidden='true'], [hidden], script, style"));
  const rectangles = new Map<Element, DOMRect>();
  const rect = (card: Element) => {
    let box = rectangles.get(card);
    if (!box) { box = card.getBoundingClientRect(); rectangles.set(card, box); }
    return box;
  };
  function measure(start: Edge, end: Edge, ordered: Element[]) {
    if (!enabled[start] && !enabled[end]) return;
    // Lists and grid rows are ordered along the scrolling axis. Skip distant
    // rows, retaining the padding band just outside the viewport so a trailing
    // card edge fades away continuously instead of disappearing in one frame.
    let low = 0;
    let high = ordered.length;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (rect(ordered[middle])[end] < clip[start] - padding[start]) low = middle + 1;
      else high = middle;
    }
    let startDistance = Infinity;
    let endDistance = Infinity;
    for (let index = low; index < ordered.length; index++) {
      const box = rect(ordered[index]);
      if (box[start] > clip[end] + padding[end]) break;
      if (box.width <= 0 || box.height <= 0) continue;
      if (start === "top" ? box.right <= clip.left || box.left >= clip.right : box.bottom <= clip.top || box.top >= clip.bottom) continue;
      startDistance = Math.min(startDistance, Math.max(box[start] - clip[start], clip[start] - box[end], 0));
      endDistance = Math.min(endDistance, Math.max(box[start] - clip[end], clip[end] - box[end], 0));
    }
    for (const [edge, distance] of [[start, startDistance], [end, endDistance]] as const) {
      if (!enabled[edge]) continue;
      opacity[edge] = padding[edge] > 0
        ? Math.max(0, Math.min(1, 1 - distance / padding[edge]))
        : distance <= 0 ? 1 : 0;
    }
  }
  measure("top", "bottom", cards);
  measure("left", "right", rtl ? [...cards].reverse() : cards);
  return opacity;
}
