import { createScrollbarFrame } from "./scrollbar-frame";

let nextViewportId = 0;
/** Figma Scrollbar 185:344: fixed 6 × 120px rail (narrower than the Figma 8px), proportional thumb. */
export function createViewportScrollbar(viewport: HTMLElement, schedule: () => void) {
  const frame = createScrollbarFrame(viewport);
  const rail = document.createElement("div");
  const thumb = document.createElement("span");
  rail.className = "viewport-scrollbar";
  thumb.className = "viewport-scrollbar-thumb";
  rail.append(thumb);
  frame.element.append(rail);
  rail.role = "scrollbar";
  rail.tabIndex = 0;
  rail.setAttribute("aria-orientation", "vertical");
  const generatedId = !viewport.id;
  if (generatedId) viewport.id = `scroll-viewport-${++nextViewportId}`;
  rail.setAttribute("aria-controls", viewport.id);
  rail.setAttribute("aria-label", `${viewport.getAttribute("aria-label") ?? "Content"} scrollbar`);
  let thumbHeight = 120;
  let dragging: { pointer: number; y: number; scroll: number } | null = null;
  let hideTimer = 0;
  let disposed = false;
  let hovered = false;
  const reveal = () => {
    if (disposed || rail.hidden) return;
    window.clearTimeout(hideTimer);
    rail.classList.add("is-visible");
    if (!dragging && !hovered) hideTimer = window.setTimeout(() => {
      rail.classList.remove("is-visible");
      hideTimer = 0;
    }, 1000);
  };
  const onScroll = () => reveal();
  const onInput = (event: Event) => {
    if (event.target instanceof Element && event.target.closest("[data-viewport-scrollbar]") === viewport) reveal();
  };
  const onPointerEnter = (event: PointerEvent) => {
    if (event.pointerType === "touch") return;
    hovered = true;
    reveal();
  };
  const onPointerLeave = (event: PointerEvent) => {
    if (event.pointerType === "touch") return;
    // The rail is a sibling of the elastic list, but part of the same hover area.
    if (event.relatedTarget instanceof Node && (viewport.contains(event.relatedTarget) || rail.contains(event.relatedTarget))) return;
    hovered = false;
    reveal();
  };
  for (const target of [viewport, rail]) {
    target.addEventListener("pointerenter", onPointerEnter);
    target.addEventListener("pointerleave", onPointerLeave);
  }
  viewport.addEventListener("scroll", onScroll, { passive: true });
  viewport.addEventListener("wheel", onInput, { passive: true });
  viewport.addEventListener("touchmove", onInput, { passive: true });
  const maximum = () => Math.max(0, viewport.scrollHeight - viewport.clientHeight);
  const move = (value: number) => { reveal(); viewport.scrollTop = Math.max(0, Math.min(maximum(), value)); schedule(); };
  // The rail is a sibling of the list, so route wheel input back to that list.
  rail.addEventListener("wheel", event => {
    event.preventDefault(); event.stopPropagation();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1;
    move(viewport.scrollTop + event.deltaY * unit);
  }, { passive: false });
  rail.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    event.preventDefault(); event.stopPropagation();
    // Pointer dragging must neither create nor inherit a keyboard focus ring.
    rail.blur();
    if (event.target !== thumb) {
      const fraction = (event.clientY - rail.getBoundingClientRect().top - thumbHeight / 2) / (120 - thumbHeight);
      move(fraction * maximum());
    }
    dragging = { pointer: event.pointerId, y: event.clientY, scroll: viewport.scrollTop };
    reveal();
    rail.setPointerCapture(event.pointerId);
  });
  rail.addEventListener("pointermove", event => {
    if (!dragging || dragging.pointer !== event.pointerId) return;
    move(dragging.scroll + (event.clientY - dragging.y) * maximum() / Math.max(1, 120 - thumbHeight));
  });
  const stop = () => { dragging = null; reveal(); };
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
      const overflowing = /^(auto|scroll)$/.test(getComputedStyle(viewport).overflowY) && maximum() > 1;
      rail.hidden = !overflowing || viewport.clientHeight < 120;
      frame.element.hidden = rail.hidden;
      const custom = !rail.hidden;
      if (viewport.hasAttribute("data-viewport-scrollbar") !== custom) {
        viewport.toggleAttribute("data-viewport-scrollbar", custom); schedule();
      }
      if (!custom) {
        window.clearTimeout(hideTimer);
        rail.classList.remove("is-visible");
        return;
      }
      frame.update();
      if (hovered) reveal();
      const padding = parseFloat(getComputedStyle(viewport).paddingRight);
      thumbHeight = Math.max(12, Math.min(120, 120 * viewport.clientHeight / viewport.scrollHeight));
      const scroll = Math.max(0, Math.min(maximum(), viewport.scrollTop));
      // Safari exposes the native spring, including inertia after touch release,
      // as scrollTop outside [0, maximum]. Follow it instead of inventing a spring.
      const activePull = viewport.scrollTop - scroll;
      const activeHeight = Math.max(4, thumbHeight / (1 + Math.abs(activePull) / 40));
      const offset = activePull < 0 ? 0 : activePull > 0 ? 120 - activeHeight : (120 - thumbHeight) * scroll / maximum();
      // Resolve the center in CSS so fractional grid widths/heights are preserved.
      Object.assign(rail.style, { top: "calc(50% - 60px)",
        left: `calc(100% - ${padding / 2 + 3}px)` });
      Object.assign(thumb.style, { height: `${activeHeight}px`, transform: `translateY(${offset}px)` });
      rail.setAttribute("aria-valuemin", "0");
      rail.setAttribute("aria-valuemax", String(Math.round(maximum())));
      rail.setAttribute("aria-valuenow", String(Math.round(scroll)));
      if (activePull) { reveal(); schedule(); }
    },
    remove() {
      disposed = true;
      window.clearTimeout(hideTimer);
      viewport.removeEventListener("scroll", onScroll);
      viewport.removeEventListener("wheel", onInput);
      viewport.removeEventListener("touchmove", onInput);
      for (const target of [viewport, rail]) {
        target.removeEventListener("pointerenter", onPointerEnter);
        target.removeEventListener("pointerleave", onPointerLeave);
      }
      frame.remove();
      rail.remove(); viewport.removeAttribute("data-viewport-scrollbar"); if (generatedId) viewport.removeAttribute("id");
    },
  };
}
