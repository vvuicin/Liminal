import { createViewportScrollbar } from "./viewport-scrollbar";

/** Figma's clipping scrim, shared by every actual scroll viewport. */
export function installScrollFades(root: HTMLElement) {
  const targets = new Map<HTMLElement, HTMLDivElement>();
  const positioned = new Map<HTMLElement, string>();
  const scrollbars = new Map<HTMLElement, ReturnType<typeof createViewportScrollbar>>();
  let frame = 0;
  let disposed = false;
  const observed = new Set<Element>();

  function schedule() {
    if (!disposed && !frame) frame = requestAnimationFrame(update);
  }
  const resize = new ResizeObserver(schedule);
  function observe(node: Element) {
    if (!observed.has(node)) { observed.add(node); resize.observe(node); }
  }
  function discover(node: Element) {
    if (!(node instanceof HTMLElement)) return;
    if (node.closest(".scroll-fade-viewport, .viewport-scrollbar")) return;
    const style = getComputedStyle(node);
    if (![style.overflowX, style.overflowY].some(value => /^(auto|scroll)$/.test(value))) return;
    if (!targets.has(node)) {
      const scrim = document.createElement("div");
      scrim.className = "scroll-fade-viewport";
      scrim.setAttribute("aria-hidden", "true");
      for (const edge of ["top", "bottom", "left", "right"]) {
        const gradient = document.createElement("i");
        gradient.className = `scroll-fade-edge scroll-fade-${edge}`;
        scrim.append(gradient);
      }
      if (style.position === "static") {
        positioned.set(node, node.style.position);
        node.style.position = "relative";
      }
      // The scroll viewport itself clips both its content and its gradient.
      // No external layer or separately rounded mask is involved.
      node.append(scrim);
      targets.set(node, scrim);
      scrollbars.set(node, createViewportScrollbar(node, schedule));
      observe(node);
    }
    for (const child of node.children) if (!child.matches(".scroll-fade-viewport, .viewport-scrollbar")) observe(child);
  }
  function scan() {
    root.querySelectorAll("*").forEach(discover);
    schedule();
  }
  function update() {
    frame = 0;
    for (const node of observed) if (!root.contains(node)) { resize.unobserve(node); observed.delete(node); }
    for (const [node, scrim] of targets) {
      if (!root.contains(node)) {
        resize.unobserve(node);
        scrim.remove();
        targets.delete(node);
        positioned.delete(node);
        scrollbars.get(node)?.remove(); scrollbars.delete(node);
        continue;
      }
      if (scrim.parentElement !== node) node.append(scrim);
      scrollbars.get(node)?.update();
      const style = getComputedStyle(node);
      const vertical = /^(auto|scroll)$/.test(style.overflowY);
      const horizontal = /^(auto|scroll)$/.test(style.overflowX);
      // A reserved vertical gutter reduces clientWidth without extending Chromium's
      // horizontal scroll range. Do not leave a false right-edge fade at the end.
      const horizontalViewport = style.scrollbarGutter.includes("stable")
        ? node.offsetWidth - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth)
        : node.clientWidth;
      const edges = {
        top: vertical && node.scrollTop > 1,
        bottom: vertical && node.scrollHeight - node.clientHeight - node.scrollTop > 1,
        left: horizontal && node.scrollLeft > 1,
        right: horizontal && node.scrollWidth - horizontalViewport - node.scrollLeft > 1,
      };
      scrim.hidden = !node.getClientRects().length || !Object.values(edges).some(Boolean);
      if (scrim.hidden) continue;
      const bounds = node.getBoundingClientRect();
      const borderWidth = parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
      const borderHeight = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
      const gutterWidth = Math.max(0, node.offsetWidth - node.clientWidth - Math.round(borderWidth));
      const gutterHeight = Math.max(0, node.offsetHeight - node.clientHeight - Math.round(borderHeight));
      Object.assign(scrim.style, {
        // Absolute coordinates are in the scrollable content plane. Compensating
        // for scroll keeps the overlay at the viewport edge, inside its mask.
        left: `${node.scrollLeft}px`, top: `${node.scrollTop}px`,
        // Preserve fractional bounds without letting a percentage-sized overlay
        // expand the scroll range at its old scroll offset during a resize.
        width: `${bounds.width - borderWidth - gutterWidth}px`,
        height: `${bounds.height - borderHeight - gutterHeight}px`,
      });
      for (const [edge, visible] of Object.entries(edges)) scrim.classList.toggle(`fade-${edge}`, visible);
    }
  }
  const mutations = new MutationObserver(records => {
    let changed = false;
    for (const record of records) {
      if (record.target instanceof Element && record.target.closest(".scroll-fade-viewport, .viewport-scrollbar")) continue;
      changed = true;
      if (record.type === "attributes") discover(record.target as Element);
      for (const added of record.addedNodes) if (added instanceof Element) {
        discover(added); added.querySelectorAll("*").forEach(discover);
      }
    }
    if (changed) schedule();
  });
  mutations.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "open"] });
  document.addEventListener("scroll", schedule, true);
  window.addEventListener("resize", scan);
  root.addEventListener("load", schedule, true);
  document.fonts.ready.then(schedule);
  scan();
  return () => {
    disposed = true;
    cancelAnimationFrame(frame); mutations.disconnect(); resize.disconnect();
    for (const scrim of targets.values()) scrim.remove();
    for (const scrollbar of scrollbars.values()) scrollbar.remove();
    for (const [node, position] of positioned) node.style.position = position;
    document.removeEventListener("scroll", schedule, true);
    window.removeEventListener("resize", scan); root.removeEventListener("load", schedule, true);
  };
}
