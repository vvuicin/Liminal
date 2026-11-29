import { createViewportScrollbar } from "./viewport-scrollbar";
import { viewportEdgeOpacity } from "./viewport-edge-opacity";

/** Figma's clipping scrim, shared by every actual scroll viewport. */
export function installScrollFades(root: HTMLElement) {
  const targets = new Map<HTMLElement, { layer: HTMLDivElement; scrim: HTMLDivElement }>();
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
    if (node.closest(".scroll-fade-layer, .viewport-scrollbar-frame, .candidate-card, .search-result-card, .killmail-preview")) return;
    const style = getComputedStyle(node);
    if (![style.overflowX, style.overflowY].some(value => /^(auto|scroll)$/.test(value))) return;
    if (!targets.has(node)) {
      const layer = document.createElement("div");
      layer.className = "scroll-fade-layer";
      const scrim = document.createElement("div");
      scrim.className = "scroll-fade-viewport";
      for (const edge of ["top", "bottom", "left", "right"]) {
        const gradient = document.createElement("i");
        gradient.className = `scroll-fade-edge scroll-fade-${edge}`;
        gradient.setAttribute("aria-hidden", "true");
        scrim.append(gradient);
      }
      if (style.position === "static") {
        positioned.set(node, node.style.position);
        node.style.position = "relative";
      }
      // A content-sized, out-of-flow layer gives the sticky frame its entire
      // travel range. Native scrolling pins the frame without JS compensation.
      layer.append(scrim);
      node.append(layer);
      targets.set(node, { layer, scrim });
      scrollbars.set(node, createViewportScrollbar(node, schedule));
      observe(node);
    }
    for (const child of node.children) if (!child.matches(".scroll-fade-layer, .viewport-scrollbar-frame")) observe(child);
  }
  function scan() {
    root.querySelectorAll("*").forEach(discover);
    schedule();
  }
  function update() {
    frame = 0;
    for (const node of observed) if (!root.contains(node)) { resize.unobserve(node); observed.delete(node); }
    for (const [node, { layer, scrim }] of targets) {
      if (!root.contains(node)) {
        resize.unobserve(node);
        layer.remove();
        targets.delete(node);
        positioned.delete(node);
        scrollbars.get(node)?.remove(); scrollbars.delete(node);
        continue;
      }
      if (layer.parentElement !== node) node.append(layer);
      // Measure only real content so the layer cannot retain an obsolete scroll
      // range after content shrinks or the viewport grows. This never paints.
      layer.hidden = true;
      scrollbars.get(node)?.update();
      const style = getComputedStyle(node);
      const vertical = /^(auto|scroll)$/.test(style.overflowY);
      const horizontal = /^(auto|scroll)$/.test(style.overflowX);
      const rtl = style.direction === "rtl";
      // A reserved vertical gutter reduces clientWidth without extending Chromium's
      // horizontal scroll range. Do not leave a false right-edge fade at the end.
      const horizontalViewport = style.scrollbarGutter.includes("stable")
        ? node.offsetWidth - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth)
        : node.clientWidth;
      const edges = {
        top: vertical && node.scrollTop > 0.01,
        bottom: vertical && node.scrollHeight - node.clientHeight - node.scrollTop > 0.01,
        left: horizontal && (rtl ? node.scrollWidth - horizontalViewport + node.scrollLeft > 0.01 : node.scrollLeft > 0.01),
        right: horizontal && (rtl ? node.scrollLeft < -0.01 : node.scrollWidth - horizontalViewport - node.scrollLeft > 0.01),
      };
      const bounds = node.getBoundingClientRect();
      const borderWidth = parseFloat(style.borderLeftWidth) + parseFloat(style.borderRightWidth);
      const borderHeight = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
      const gutterWidth = Math.max(0, node.offsetWidth - node.clientWidth - Math.round(borderWidth));
      const gutterHeight = Math.max(0, node.offsetHeight - node.clientHeight - Math.round(borderHeight));
      const width = bounds.width - borderWidth - gutterWidth;
      const height = bounds.height - borderHeight - gutterHeight;
      const top = bounds.top + parseFloat(style.borderTopWidth);
      const left = bounds.left + parseFloat(style.borderLeftWidth) + (rtl ? gutterWidth : 0);
      const opacity = viewportEdgeOpacity(node, { top, left, bottom: top + height, right: left + width }, edges, {
        top: parseFloat(style.paddingTop), bottom: parseFloat(style.paddingBottom),
        left: parseFloat(style.paddingLeft), right: parseFloat(style.paddingRight),
      }, rtl);
      for (const [edge, alpha] of Object.entries(opacity)) {
        scrim.style.setProperty(`--scroll-fade-${edge}-opacity`, String(alpha));
        scrim.classList.toggle(`fade-${edge}`, alpha > 0);
      }
      scrim.hidden = !node.getClientRects().length || !Object.values(opacity).some(alpha => alpha > 0);
      if (scrim.hidden) continue;
      Object.assign(layer.style, {
        left: rtl ? "auto" : "0px", right: rtl ? "0px" : "auto",
        width: `${node.scrollWidth - node.clientWidth + width}px`,
        height: `${node.scrollHeight - node.clientHeight + height}px`,
      });
      Object.assign(scrim.style, {
        // Sticky insets start at the scrollport's content edge; cancel its
        // padding so the frame covers the complete padding box, including corners.
        top: `${-parseFloat(style.paddingTop)}px`,
        left: rtl ? "auto" : `${-parseFloat(style.paddingLeft)}px`,
        right: rtl ? `${-parseFloat(style.paddingRight)}px` : "auto",
        width: `${width}px`, height: `${height}px`,
      });
      layer.hidden = false;
    }
  }
  const mutations = new MutationObserver(records => {
    let changed = false;
    for (const record of records) {
      if (record.target instanceof Element && record.target.closest(".scroll-fade-layer, .viewport-scrollbar-frame")) continue;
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
    for (const { layer } of targets.values()) layer.remove();
    for (const scrollbar of scrollbars.values()) scrollbar.remove();
    for (const [node, position] of positioned) node.style.position = position;
    document.removeEventListener("scroll", schedule, true);
    window.removeEventListener("resize", scan); root.removeEventListener("load", schedule, true);
  };
}
