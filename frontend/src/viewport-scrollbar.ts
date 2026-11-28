let nextViewportId = 0;
/** Figma Scrollbar 185:344: fixed 8 × 120px rail, proportional thumb. */
export function createViewportScrollbar(viewport: HTMLElement, schedule: () => void, frame: HTMLElement) {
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
  let pull = 0;
  let touch: { x: number; y: number; lastY: number } | null = null;
  let dragging: { pointer: number; y: number; scroll: number } | null = null;
  const maximum = () => Math.max(0, viewport.scrollHeight - viewport.clientHeight);
  const move = (value: number) => { viewport.scrollTop = Math.max(0, Math.min(maximum(), value)); schedule(); };
  const release = () => { touch = null; pull = 0; schedule(); };
  const touchStart = (event: TouchEvent) => {
    release();
    if (event.touches.length !== 1 || rail.hidden || !(event.target instanceof Element)
      || event.target.closest("[data-viewport-scrollbar]") !== viewport || rail.contains(event.target)) return;
    const point = event.touches[0];
    touch = { x: point.clientX, y: point.clientY, lastY: point.clientY };
  };
  const touchMove = (event: TouchEvent) => {
    if (!touch) return;
    if (event.touches.length !== 1) { release(); return; }
    const point = event.touches[0];
    const delta = touch.lastY - point.clientY;
    touch.lastY = point.clientY;
    // Horizontal timeline gestures should not compress a vertical scrollbar.
    if (Math.abs(point.clientX - touch.x) > Math.abs(point.clientY - touch.y)) pull = 0;
    else if (viewport.scrollTop <= 0) pull = Math.min(0, pull + delta);
    else if (viewport.scrollTop >= maximum() - 1) pull = Math.max(0, pull + delta);
    else pull = 0;
    schedule();
  };
  viewport.addEventListener("touchstart", touchStart, { passive: true });
  viewport.addEventListener("touchmove", touchMove, { passive: true });
  viewport.addEventListener("touchend", release, { passive: true });
  viewport.addEventListener("touchcancel", release, { passive: true });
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
      if (rail.parentElement !== frame) frame.append(rail);
      const overflowing = /^(auto|scroll)$/.test(getComputedStyle(viewport).overflowY) && maximum() > 1;
      rail.hidden = !overflowing || viewport.clientHeight < 120;
      const custom = !rail.hidden;
      if (viewport.hasAttribute("data-viewport-scrollbar") !== custom) {
        viewport.toggleAttribute("data-viewport-scrollbar", custom); schedule();
      }
      if (!custom) return;
      const padding = parseFloat(getComputedStyle(viewport).paddingRight);
      thumbHeight = Math.max(12, Math.min(120, 120 * viewport.clientHeight / viewport.scrollHeight));
      const scroll = Math.max(0, Math.min(maximum(), viewport.scrollTop));
      const activePull = scroll <= 0 ? Math.min(0, pull) : scroll >= maximum() - 1 ? Math.max(0, pull) : 0;
      const activeHeight = Math.max(4, thumbHeight / (1 + Math.abs(activePull) / 40));
      const offset = activePull < 0 ? 0 : activePull > 0 ? 120 - activeHeight : (120 - thumbHeight) * scroll / maximum();
      // Resolve the center in CSS so fractional grid widths/heights are preserved.
      Object.assign(rail.style, { top: "calc(50% - 60px)",
        left: `calc(100% - ${padding / 2 + 4}px)` });
      Object.assign(thumb.style, { height: `${activeHeight}px`, transform: `translateY(${offset}px)` });
      rail.setAttribute("aria-valuemin", "0");
      rail.setAttribute("aria-valuemax", String(Math.round(maximum())));
      rail.setAttribute("aria-valuenow", String(Math.round(scroll)));
    },
    remove() {
      viewport.removeEventListener("touchstart", touchStart);
      viewport.removeEventListener("touchmove", touchMove);
      viewport.removeEventListener("touchend", release);
      viewport.removeEventListener("touchcancel", release);
      rail.remove(); viewport.removeAttribute("data-viewport-scrollbar"); if (generatedId) viewport.removeAttribute("id");
    },
  };
}
