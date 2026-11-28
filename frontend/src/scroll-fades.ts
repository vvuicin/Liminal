/** Figma's clipping scrim, shared by every actual scroll viewport. */
export function installScrollFades(root: HTMLElement) {
  const targets = new Map<HTMLElement, HTMLDivElement>();
  const layer = document.createElement("div");
  layer.className = "scroll-fade-layer";
  layer.setAttribute("aria-hidden", "true");
  document.body.append(layer);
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
    const style = getComputedStyle(node);
    if (![style.overflowX, style.overflowY].some(value => /^(auto|scroll)$/.test(value))) return;
    if (!targets.has(node)) {
      const scrim = document.createElement("div");
      scrim.className = "scroll-fade-viewport";
      for (const edge of ["top", "bottom", "left", "right"]) {
        const gradient = document.createElement("i");
        gradient.className = `scroll-fade-edge scroll-fade-${edge}`;
        scrim.append(gradient);
      }
      layer.append(scrim);
      targets.set(node, scrim);
      observe(node);
    }
    for (const child of node.children) observe(child);
  }
  function scan() {
    root.querySelectorAll("*").forEach(discover);
    schedule();
  }
  function update() {
    frame = 0;
    for (const node of observed) if (!root.contains(node)) { resize.unobserve(node); observed.delete(node); }
    const modal = root.querySelector('[aria-modal="true"]');
    for (const [node, scrim] of targets) {
      if (!root.contains(node)) {
        resize.unobserve(node);
        scrim.remove();
        targets.delete(node);
        continue;
      }
      const bounds = node.getBoundingClientRect();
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
      scrim.hidden = !node.getClientRects().length || !Object.values(edges).some(Boolean)
        || Boolean(modal && !modal.contains(node)) || bounds.bottom <= 0 || bounds.top >= innerHeight;
      if (scrim.hidden) continue;
      Object.assign(scrim.style, {
        left: `${bounds.left + node.clientLeft}px`, top: `${bounds.top + node.clientTop}px`,
        // The scrim is rectangular: rounding it reveals clipped cards at its corners.
        // clientWidth covers the entire content/padding box, leaving only the native rail clear.
        width: `${node.clientWidth}px`, height: `${node.clientHeight}px`,
      });
      // Respect ancestor clipping (including panels inside a scrolling modal).
      let left = 0, right = 0, top = 0, bottom = 0;
      for (let parent = node.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
        const parentStyle = getComputedStyle(parent);
        if (!/(auto|scroll|hidden|clip)/.test(`${parentStyle.overflowX} ${parentStyle.overflowY}`)) continue;
        const box = parent.getBoundingClientRect();
        if (parentStyle.overflowY !== "visible") { top = Math.max(top, box.top - bounds.top); bottom = Math.max(bottom, bounds.bottom - box.bottom); }
        if (parentStyle.overflowX !== "visible") { left = Math.max(left, box.left - bounds.left); right = Math.max(right, bounds.right - box.right); }
      }
      scrim.style.clipPath = `inset(${top}px ${right}px ${bottom}px ${left}px)`;
      for (const [edge, visible] of Object.entries(edges)) scrim.classList.toggle(`fade-${edge}`, visible);
    }
  }
  const mutations = new MutationObserver(records => {
    for (const record of records) {
      if (record.type === "attributes") discover(record.target as Element);
      for (const added of record.addedNodes) if (added instanceof Element) {
        discover(added); added.querySelectorAll("*").forEach(discover);
      }
    }
    schedule();
  });
  mutations.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "open"] });
  document.addEventListener("scroll", schedule, true);
  window.addEventListener("resize", scan);
  root.addEventListener("load", schedule, true);
  document.fonts.ready.then(schedule);
  scan();
  return () => {
    disposed = true;
    cancelAnimationFrame(frame); mutations.disconnect(); resize.disconnect(); layer.remove();
    document.removeEventListener("scroll", schedule, true);
    window.removeEventListener("resize", scan); root.removeEventListener("load", schedule, true);
  };
}
