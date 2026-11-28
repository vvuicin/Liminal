let nextViewportId = 0;
/** Figma Scrollbar 185:344: fixed 8 × 120px rail, proportional thumb. */
export function createViewportScrollbar(viewport: HTMLElement, schedule: () => void) {
  const rail = document.createElement("div");
  const thumb = document.createElement("span");
  rail.className = "viewport-scrollbar";
  thumb.className = "viewport-scrollbar-thumb";
  rail.append(thumb);
  rail.role = "scrollbar";
  rail.tabIndex = 0;
  rail.setAttribute("aria-orientation", "vertical");
  const generatedId = !viewport.id;
  if (generatedId) viewport.id = `scroll-viewport-${++nextViewportId}`;
  rail.setAttribute("aria-controls", viewport.id);
  rail.setAttribute("aria-label", `${viewport.getAttribute("aria-label") ?? "Content"} scrollbar`);
  let thumbHeight = 120;
  let dragging: { pointer: number; y: number; scroll: number } | null = null;
  const maximum = () => Math.max(0, viewport.scrollHeight - viewport.clientHeight);
  const move = (value: number) => { viewport.scrollTop = Math.max(0, Math.min(maximum(), value)); schedule(); };
  rail.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    event.preventDefault(); event.stopPropagation(); rail.focus({ preventScroll: true });
    if (event.target !== thumb) {
      const fraction = (event.clientY - rail.getBoundingClientRect().top - thumbHeight / 2) / (120 - thumbHeight);
      move(fraction * maximum());
    }
    dragging = { pointer: event.pointerId, y: event.clientY, scroll: viewport.scrollTop };
    rail.setPointerCapture(event.pointerId);
  });
  rail.addEventListener("pointermove", event => {
    if (!dragging || dragging.pointer !== event.pointerId) return;
    move(dragging.scroll + (event.clientY - dragging.y) * maximum() / Math.max(1, 120 - thumbHeight));
  });
  const stop = () => { dragging = null; };
  rail.addEventListener("pointerup", stop);
  rail.addEventListener("pointercancel", stop);
  rail.addEventListener("lostpointercapture", stop);
  rail.addEventListener("keydown", event => {
    const next = { ArrowDown: viewport.scrollTop + 40, ArrowUp: viewport.scrollTop - 40,
      PageDown: viewport.scrollTop + viewport.clientHeight, PageUp: viewport.scrollTop - viewport.clientHeight,
      Home: 0, End: maximum() }[event.key];
    if (next === undefined) return;
    event.preventDefault(); event.stopPropagation(); move(next);
  });
  return {
    element: rail,
    update() {
      if (rail.parentElement !== viewport) viewport.append(rail);
      const overflowing = /^(auto|scroll)$/.test(getComputedStyle(viewport).overflowY) && maximum() > 1;
      rail.hidden = !overflowing || viewport.clientHeight < 120;
      const custom = !rail.hidden;
      if (viewport.hasAttribute("data-viewport-scrollbar") !== custom) {
        viewport.toggleAttribute("data-viewport-scrollbar", custom); schedule();
      }
      if (!custom) return;
      const padding = parseFloat(getComputedStyle(viewport).paddingRight);
      thumbHeight = Math.max(12, Math.min(120, 120 * viewport.clientHeight / viewport.scrollHeight));
      // Resolve the center in CSS so fractional grid widths/heights are preserved.
      Object.assign(rail.style, { top: `calc(50% - 60px + ${viewport.scrollTop}px)`,
        left: `calc(100% - ${padding / 2 + 4}px + ${viewport.scrollLeft}px)` });
      Object.assign(thumb.style, { height: `${thumbHeight}px`,
        transform: `translateY(${(120 - thumbHeight) * viewport.scrollTop / maximum()}px)` });
      rail.setAttribute("aria-valuemin", "0");
      rail.setAttribute("aria-valuemax", String(Math.round(maximum())));
      rail.setAttribute("aria-valuenow", String(Math.round(viewport.scrollTop)));
    },
    remove() { rail.remove(); viewport.removeAttribute("data-viewport-scrollbar"); if (generatedId) viewport.removeAttribute("id"); },
  };
}
